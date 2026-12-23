#!/usr/bin/env python3
"""optmem-gates: System-One-style control layer over OptMem.

Three deterministic mechanisms inspired by Jev-Mem (arXiv:2609.23986),
implemented without any model calls — pure heuristics over the memo CLI:

  admit <text>      write-admission gate: ADMIT / REVIEW / SKIP
  recall <regex>    budgeted recall: top-k results within a char budget
  find <query>      adaptive search: recall, then zoom only while the
                    tree nodes still add query-relevant information

No LLM, no embeddings, no network — memory-safe by construction.
"""

import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

MEMO = str(Path.home() / ".optmem/memo")
JEV_DIR = str(Path.home() / ".local/share/local-agent/jev/jev")
JEV_BIN = os.path.join(JEV_DIR, "jev")
JEV_URL = "http://127.0.0.1:8017"
SHADOW_LOG = str(Path.home() /
                 ".local/share/local-agent/trajectories/memo_gates.jsonl")

# waku-agent slot_gate KEEP rubric, retargeted from personal facts to
# agent memories. Score is the probability-weighted mean of 0-3 levels;
# KEEP_MIN drops only what jev rates "never" (waku's measured default).
KEEP_LEVELS = [
    "Never. Transient, trivial, or already known — a later session gains nothing.",
    "Rarely. Session-scoped detail unlikely to matter after this task ends.",
    "Often. A fact, decision, path, or gotcha a later session would reuse.",
    "Always. Forgetting this would cause a real repeated mistake.",
]
KEEP_MIN = 1.0
STOP = {"the", "a", "an", "and", "or", "of", "to", "in", "on", "for", "is",
        "are", "was", "be", "with", "that", "this", "it", "as", "at", "by"}


def memo(*args) -> str:
    r = subprocess.run([MEMO, *args], capture_output=True, text=True,
                       timeout=30)
    return r.stdout


def terms(text: str) -> set:
    return {t for t in re.findall(r"[a-zA-Z0-9_./-]{3,}", text.lower())
            if t not in STOP}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / len(a | b) if a | b else 0.0


# ---------- 1. write-admission gate ----------

def admit(text: str) -> tuple[str, list[str]]:
    reasons = []
    t = terms(text)
    # memo note/import enforce UTF-8 BYTES (memo: n = len(text.encode()));
    # measure the same unit here or multibyte text passes the gate and
    # fails at Tier 0.
    if len(text.encode()) > 280:
        return "SKIP", ["over 280-byte OptMem limit"]
    if len(t) < 3:
        return "SKIP", ["too few content terms to be searchable"]

    # transient-state heuristic: memories should outlive the session
    transient = re.search(r"\b(currently|right now|today i|working on|"
                          r"just (started|finished)|will (do|try)|tbd)\b",
                          text, re.I)
    if transient:
        reasons.append("transient/session-scoped phrasing")

    concrete = bool(re.search(r"(\d|\.md\b|\.py\b|/|http|commit|arxiv|"
                              r"#[0-9]|src:)", text))
    if not concrete:
        reasons.append("no concrete artifact, path, number, or id")

    # typed-note conventions (docs/systems/optmem/ARCHITECTURE.md,
    # Phase 3): [fact]/[decision] take the ADMIT path unchanged;
    # [inference] (unverified claim), [correction] (amends the record —
    # worth a human glance before it propagates), and notes with NO
    # recognized type prefix all default to REVIEW. [skill]/[episode]
    # are recognized types and stay neutral. status: and src: tokens
    # are RECOGNIZED provenance/claim-status markers, not gated on
    # their own — except status:proposed, which marks an undecided
    # decision and stays a REVIEW trigger. Advisory only: REVIEW never
    # blocks the write.
    mtype = re.match(r"\s*\[(fact|decision|inference|correction|skill|"
                     r"episode)\]", text, re.I)
    mname = mtype.group(1).lower() if mtype else None
    if mname == "inference":
        reasons.append("typed [inference] — unverified claim")
    elif mname == "correction":
        reasons.append("typed [correction] — amends the record; "
                       "verify before relying")
    if re.search(r"\bstatus:\s*proposed\b", text, re.I):
        reasons.append("status:proposed — decision not yet adopted")

    # GAPMem-inspired applicability signal (arXiv:2612.05422): a note
    # may declare where it applies via `scope: <context>` or
    # `applies: <context>`. Presence is a positive, deterministic
    # signal: it substitutes for a missing type prefix (boundary-first
    # admission — the memory carries its context, not just content),
    # but does NOT rescue [inference]/[correction] or other penalties.
    scoped = bool(re.search(r"\b(?:scope|applies):\s*\S+", text, re.I))
    if mname is None and not scoped:
        reasons.append("no recognized type prefix "
                       "([fact]/[decision]/[inference]/[correction]) "
                       "and no scope:/applies: declaration")

    # dedup: pull recall hits on the rarest terms
    keys = sorted(t, key=len, reverse=True)[:4]
    hits = memo("recall", "|".join(re.escape(k) for k in keys))
    hit_lines = [l for l in hits.splitlines() if l.strip()]
    dup = False
    for line in hit_lines[:15]:
        m = re.search(r"#\d+[-\d]*\s*(.*)", line)
        body = m.group(1) if m else line
        if jaccard(t, terms(body)) > 0.6:
            dup = True
            reasons.append(f"near-duplicate of existing memory: {line[:70]}")
            break
    if dup:
        return "SKIP", reasons

    return ("REVIEW" if reasons else "ADMIT"), reasons


# ---------- 1b. jev-scored keep gate (waku slot_gate pattern) ----------
# Fails open: any jev error returns None and the deterministic verdict stands.
# Jev can only downgrade ADMIT -> REVIEW, never upgrade or block a SKIP.

def jev_health() -> bool:
    try:
        with urllib.request.urlopen(JEV_URL + "/health", timeout=3) as r:
            return r.status == 200
    except Exception:
        return False


def ensure_jev() -> bool:
    if jev_health():
        return True
    if not os.path.exists(JEV_BIN):
        return False
    subprocess.Popen([JEV_BIN, "serve", "--threads", "2"], cwd=JEV_DIR,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    for _ in range(60):
        time.sleep(1)
        if jev_health():
            return True
    return False


def jev_keep(text: str) -> float | None:
    """Jev score for 'would a later session need this memory?' 0-3, or None."""
    if not ensure_jev():
        return None
    payload = {
        "model": "jev-latest",
        "state": "One-line memory an AI agent wants to store for future sessions.",
        "questions": {
            "keep": {
                "type": "score",
                "instructions": (
                    "How often would a later agent session need this memory? "
                    f"Memory: {text}"),
                "criteria": KEEP_LEVELS,
            },
        },
    }
    try:
        req = urllib.request.Request(
            JEV_URL + "/v1/systemone",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            ans = json.load(r)["answers"]["keep"]
        return float(ans.get("score", ans.get("noul", 0)))
    except Exception:
        return None


def admit_jev(text: str) -> tuple[str, list[str], float | None]:
    verdict, reasons = admit(text)
    score = jev_keep(text)
    final = verdict
    if score is not None and verdict == "ADMIT" and score < KEEP_MIN:
        final = "REVIEW"
        reasons = reasons + [f"jev keep={score:.2f} < {KEEP_MIN}"]
    rec = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
           "text": text[:200], "det_verdict": verdict, "jev_score": score,
           "final_verdict": final}
    try:
        os.makedirs(os.path.dirname(SHADOW_LOG), exist_ok=True)
        with open(SHADOW_LOG, "a") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass
    return final, reasons, score


# ---------- 2. budgeted recall ----------

def as_regex(query: str) -> str:
    """memo recall takes ONE regex; turn a natural query into alternation."""
    ts = sorted(terms(query), key=len, reverse=True)[:6]
    return "|".join(re.escape(t) for t in ts) if ts else re.escape(query)


def recall_budgeted(query: str, max_results: int = 10,
                    max_chars: int = 4000) -> str:
    hits = memo("recall", as_regex(query))
    lines = [l for l in hits.splitlines() if l.strip()]
    q = terms(query)
    scored = []
    for l in lines:
        scored.append((jaccard(q, terms(l)), l))
    scored.sort(key=lambda x: -x[0])
    out, used = [], 0
    for _, l in scored:
        if len(out) >= max_results or used + len(l) > max_chars:
            break
        out.append(l)
        used += len(l)
    return "\n".join(out) if out else "(no memories matched)"


# ---------- 3. adaptive search (recall -> selective zoom) ----------

def find(query: str, max_zooms: int = 4, budget: int = 3000) -> str:
    q = terms(query)
    out = [recall_budgeted(query, max_results=6, max_chars=budget // 2)]
    covered = terms(" ".join(out))

    # find tree nodes whose summary mentions query terms, zoom the best one
    for _ in range(max_zooms):
        missing = q - covered
        if not missing:
            break
        tree = memo("wake", "1") + memo("wake", "2")
        best, best_score = None, 0.0
        for line in tree.splitlines():
            m = re.match(r"\s*#(\d+-\d+)\s+(.*)", line)
            if not m:
                continue
            node_terms = terms(m.group(2))
            score = jaccard(missing, node_terms)
            if score > best_score:
                best, best_score = m.group(1), score
        if not best or best_score < 0.15:
            break  # adaptive stop: no node promises new information
        detail = memo("zoom", best)
        new_terms = terms(detail) - covered
        if not new_terms:
            break
        out.append(f"--- zoom {best} ---\n{detail.strip()}")
        covered |= terms(detail)
    return "\n".join(out)[:budget]


# ---------- 4. application probes (rag-trenchcoat, arXiv:2611.22179) ----------
# Recall probes ask "what do you remember"; application probes present a
# situation that requires *using* a remembered rule without naming it —
# the axis trenchcoat shows recall benchmarks miss. Stage 1 (here) is
# deterministic: seed a temp MEMORY_DIR, run the query through
# recall/find, and check the rule memory surfaces. Stage 2 (agent
# behavior: does the delegate actually act on the surfaced rule) needs
# a reader model and stays manual — feed HIT probes to a delegate.

PROBE_SUITE = Path(__file__).with_name("probes.jsonl")


def _probe_store(seeds):
    """Temp MEMORY_DIR seeded with probe notes; returns (dir, old_env)."""
    import tempfile
    d = tempfile.mkdtemp(prefix="optmem-probe-")
    old = os.environ.get("MEMORY_DIR")
    os.environ["MEMORY_DIR"] = d
    for s in seeds:
        memo("note", s)
    return d, old


def _probe_cleanup(d, old):
    import shutil
    if old is None:
        os.environ.pop("MEMORY_DIR", None)
    else:
        os.environ["MEMORY_DIR"] = old
    shutil.rmtree(d, ignore_errors=True)


def run_probes(suite_path=None, via="both"):
    suite = Path(suite_path) if suite_path else PROBE_SUITE
    if not suite.exists():
        print(f"no probe suite at {suite}", file=sys.stderr)
        return 2
    results = []
    for line in suite.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = json.loads(line)
        pid = p["id"]
        seeds = p.get("seed", [])
        if isinstance(seeds, str):
            seeds = [seeds]
        seeds += p.get("distractors", [])
        d, old = _probe_store(seeds)
        try:
            if p.get("kind") == "admit":
                # admission-gate probe: deterministic verdict check,
                # independent of --via (admit never calls find/recall
                # budget paths, only memo recall for dedup).
                verdict, reasons = admit(p["note"])
                want = p.get("expect_verdict")
                ok = verdict == want if want else True
                results.append({"id": pid, "kind": "admit",
                                "verdict": "PASS" if ok else "FAIL",
                                "got": verdict, "want": want,
                                "reasons": reasons})
                print(f"{'PASS' if ok else 'FAIL':4} {pid:24} admit "
                      f"({verdict}" +
                      (f"; {'; '.join(reasons)})" if reasons else ")"))
                continue
            surfaces = []
            if via in ("both", "recall"):
                surfaces.append(recall_budgeted(p["query"]))
            if via in ("both", "find"):
                surfaces.append(find(p["query"]))
            out = "\n".join(surfaces)
            hit = bool(re.search(p["expect"], out, re.I)) if p.get("expect") else None
            absent = (not re.search(p["expect_absent"], out, re.I)
                      if p.get("expect_absent") else True)
            if p.get("expect") and p.get("expect_absent"):
                verdict = "HIT" if (hit and absent) else \
                          "MISS" if not hit else "LEAK"
            elif p.get("expect"):
                verdict = "HIT" if hit else "MISS"
            elif p.get("expect_absent"):
                verdict = "CLEAN" if absent else "LEAK"
            else:
                verdict = "SKIP"
            results.append({"id": pid, "kind": p.get("kind", "?"),
                            "verdict": verdict})
            print(f"{verdict:4} {pid:24} {p.get('kind','?')}")
        finally:
            _probe_cleanup(d, old)
    n_hit = sum(r["verdict"] in ("HIT", "PASS", "CLEAN") for r in results)
    n_skip = sum(r["verdict"] == "SKIP" for r in results)
    # SKIP means the probe row asserted nothing — vacuous, so it fails too.
    n_bad = sum(r["verdict"] in ("FAIL", "MISS", "LEAK", "SKIP")
                for r in results)
    print(f"\n{n_hit}/{len(results)} probes passed"
          + (f" ({n_bad} failed, {n_skip} skipped)" if n_bad or n_skip else ""))
    return 1 if n_bad else 0


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "admit" and len(sys.argv) > 2:
        args = sys.argv[2:]
        use_jev = "--jev" in args
        args = [a for a in args if a != "--jev"]
        text = " ".join(args)
        if use_jev:
            verdict, reasons, score = admit_jev(text)
            suffix = f"  (jev={score:.2f})" if score is not None else "  (jev unavailable)"
        else:
            verdict, reasons = admit(text)
            suffix = ""
        print(f"{verdict}{suffix}" + (f"  ({'; '.join(reasons)})" if reasons else ""))
    elif cmd == "recall" and len(sys.argv) > 2:
        print(recall_budgeted(" ".join(sys.argv[2:])))
    elif cmd == "find" and len(sys.argv) > 2:
        print(find(" ".join(sys.argv[2:])))
    elif cmd == "probe":
        via = "both"
        args = sys.argv[2:]
        suite = None
        if "--via" in args:
            i = args.index("--via")
            via = args[i + 1] if i + 1 < len(args) else "both"
            args = args[:i] + args[i + 2:]
        if args:
            suite = args[0]
        sys.exit(run_probes(suite, via))
    else:
        print(__doc__)


if __name__ == "__main__":
    main()
