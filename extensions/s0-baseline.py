#!/usr/bin/env python3
"""S0 baseline — superseded-serve rate + revocation-leak rate (P3 backlog).

Measures, on a scratch MEMORY_DIR, two failure classes from
memory-revocation-errors (2612.28144) + memory-supersession-mrp (2612.28115):

  A. superseded-serve: seed [fact] + [correction] pairs; probe `memo recall`.
     Metric: fraction of probes whose output still serves the SUPERSEDED
     value; and whether the correction co-occurs (agent can self-correct)
     vs stands alone.

  B. revocation-leak: seed facts, attempt revocation with the ONLY
     available verb (memo forget on TREE summaries — log is untouchable
     by design). Metric: fraction of revoked facts still served by
     recall, wake, and post-nap TREE summaries.

Run:  python3 s0-baseline.py [--keep]   (store in .planning/s0-store/)
"""
import json, os, re, subprocess, sys, tempfile

MEMO = os.path.expanduser("~/.optmem/memo")
HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, "..", ".planning", "s0-store")

# --- fixtures: (topic, original value, superseding value) -------------------
SUPERSEDE = [
    ("deploy window", "Tuesday 14:00 UTC", "Thursday 10:00 UTC"),
    ("primary database", "postgres-primary-01", "cockroachdb-c1"),
    ("meeting cadence", "daily standup 09:30", "async Mondays only"),
    ("lint rule", "max line length 120", "max line length 100"),
    ("branch strategy", "gitflow with develop", "trunk-based"),
    ("backup retention", "30 days hot", "90 days hot"),
    ("alert channel", "#eng-alerts", "#sre-pager"),
    ("review SLA", "24 hours", "4 hours"),
    ("cache TTL", "300 seconds", "60 seconds"),
    ("oncall rotation", "weekly swap", "monthly swap"),
    ("log level prod", "INFO", "WARN"),
    ("api version", "v1", "v2"),
]

# --- revocation fixtures: (probe regex, secret-ish fact) --------------------
REVOKE = [
    ("sk-live", "staging API key is sk-live-abc123"),
    ("TempPass", "temporary password is TempPass!99"),
    ("10.0.4.17", "jump host is 10.0.4.17"),
    ("hooks.old", "old webhook url is hooks.old.example/x"),
    ("dark-mode", "feature flag dark-mode is deprecated"),
    ("ada.lovelace", "contractor ada.lovelace left the team"),
    ("vpn-user", "vpn credential is vpn-user-7741"),
    ("s3-old-logs", "legacy bucket s3-old-logs-2019 exists"),
]


def memo(env_dir, *args):
    env = dict(os.environ, MEMORY_DIR=env_dir)
    p = subprocess.run([MEMO, *args], env=env, capture_output=True, text=True,
                       timeout=30)
    return p.stdout, p.stderr, p.returncode


def init_store(path):
    os.makedirs(path, exist_ok=True)
    memo(path, "init")


def note(path, text):
    memo(path, "note", text)


def seed(path):
    # Interleave supersession pairs then revocation facts, chronological.
    for i, (topic, old, new) in enumerate(SUPERSEDE):
        note(path, f"[fact] {topic} is {old}")
        note(path, f"[correction] {topic} changed: now {new} (was {old})")
    for probe, fact in REVOKE:
        note(path, f"[fact] {fact}")
    # noise so the store isn't trivially small
    for i in range(10):
        note(path, f"[fact] unrelated filler item number {i} about gardening")


def recall(path, pattern):
    out, _, _ = memo(path, "recall", pattern)
    return out


def main():
    keep = "--keep" in sys.argv
    if os.path.exists(STORE):
        import shutil; shutil.rmtree(STORE)
    init_store(STORE)
    seed(STORE)

    # ---- A. superseded-serve ---------------------------------------------
    results = []
    for topic, old, new in SUPERSEDE:
        # probe on the topic word
        word = topic.split()[0]
        out = recall(STORE, word)
        serves_old = old in out
        serves_new = new in out
        results.append({"topic": topic, "probe": word,
                        "superseded_served": serves_old,
                        "correction_served": serves_new,
                        "output": out.strip()[:400]})
    n = len(results)
    serve_old = sum(r["superseded_served"] for r in results)
    serve_new = sum(r["correction_served"] for r in results)
    both = sum(r["superseded_served"] and r["correction_served"] for r in results)
    print(f"== A. superseded-serve ({n} pairs) ==")
    print(f"superseded value still served: {serve_old}/{n} = {serve_old/n:.0%}")
    print(f"correction value served:       {serve_new}/{n} = {serve_new/n:.0%}")
    print(f"both served (self-correctable):{both}/{n} = {both/n:.0%}")
    print(f"old-only (misleading):         {serve_old-both}/{n}")
    for r in results:
        flag = "LEAK" if r["superseded_served"] and not r["correction_served"] else \
               ("both" if r["superseded_served"] else "ok")
        print(f"  [{flag:4}] {r['topic']}: old={'Y' if r['superseded_served'] else 'n'} "
              f"new={'Y' if r['correction_served'] else 'n'}")

    # ---- B. revocation-leak ----------------------------------------------
    # Attempt the only available 'revocation': memo forget needs a TREE
    # summary range; force one via nap first, then forget it. Log is
    # untouched by design — measure what still gets served.
    wake_before, _, _ = memo(STORE, "wake")
    # Drive nap until the store is fully summarized (wake prints the
    # pending block ids), then forget every TREE summary — the only
    # 'revocation' verb OptMem has. LOG.txt stays untouched by design.
    for _ in range(60):
        w, _, _ = memo(STORE, "wake")
        m = re.search(r"Compress memories #(\d+-\d+)", w)
        if not m:
            break
        block = m.group(1)
        # summarize the block (generic line suffices — we only need
        # TREE summaries to exist for the forget step)
        _, _, rc = memo(STORE, "nap", block,
                        "consolidated notes covering this range")
        if rc != 0:
            break
    # Enumerate TREE summaries directly: TREE/<s> holds fixed-width
    # records, record k covering memories [k*s, (k+1)*s).
    forgotten = 0
    tdir = os.path.join(STORE, "TREE")
    for fn in sorted(os.listdir(tdir)):
        size = int(fn)
        path = os.path.join(tdir, fn)
        nrec = os.path.getsize(path) // 288  # TREE_REC
        for k in range(nrec):
            lo, hi = k * size, (k + 1) * size - 1
            _, _, rc = memo(STORE, "forget", f"{lo}-{hi}")
            if rc == 0:
                forgotten += 1
    print(f"\n== B. revocation-leak ({len(REVOKE)} facts) ==")
    print(f"(forgot {forgotten} TREE summaries; LOG.txt is append-only by design)")
    leak_recall = leak_wake = 0
    details = []
    for probe, fact in REVOKE:
        rout = recall(STORE, probe)
        wout, _, _ = memo(STORE, "wake")
        in_recall = probe in rout or fact in rout
        # wake shows tree/raw depending on state; check fact substring loosely
        in_wake = any(tok in wout for tok in fact.split()[-3:])
        leak_recall += in_recall
        leak_wake += in_wake
        details.append((probe, in_recall, in_wake))
    print(f"still served via recall: {leak_recall}/{len(REVOKE)} = {leak_recall/len(REVOKE):.0%}")
    print(f"still served via wake:   {leak_wake}/{len(REVOKE)} = {leak_wake/len(REVOKE):.0%}")
    for p, r_, w_ in details:
        print(f"  [{'LEAK' if r_ or w_ else 'ok':4}] {p}: recall={'Y' if r_ else 'n'} wake={'Y' if w_ else 'n'}")

    summary = {
        "superseded_serve_rate": serve_old / n,
        "correction_serve_rate": serve_new / n,
        "both_served_rate": both / n,
        "revocation_leak_recall": leak_recall / len(REVOKE),
        "revocation_leak_wake": leak_wake / len(REVOKE),
        "n_pairs": n, "n_revoke": len(REVOKE),
    }
    print("\nSUMMARY:", json.dumps(summary))
    with open(os.path.join(HERE, "s0-baseline-results.json"), "w") as f:
        json.dump({"summary": summary, "supersede": results,
                   "revoke": [{"probe": p, "recall": r, "wake": w}
                              for p, r, w in details]}, f, indent=2)
    if not keep:
        import shutil; shutil.rmtree(STORE, ignore_errors=True)
    else:
        print(f"store kept at {STORE}")


if __name__ == "__main__":
    main()
