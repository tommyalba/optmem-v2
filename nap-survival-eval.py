#!/usr/bin/env python3
"""nap-survival-eval — prototype eval for usage-marker nap prompts.

Hypothesis (SMASH-inspired): memories retrieved by past `memo recall`
calls are more likely decision-relevant; marking them (†×N) in the nap
compression prompt should improve post-nap fact survival vs. unmarked
(baseline) and vs. random markers (placebo — same annotation density,
no information).

Arms:
  A baseline : MEMO_NAP_MARKERS unset, no USAGE.log
  B usage    : USAGE.log marks the durable-fact note ids
  C placebo  : USAGE.log marks the same COUNT of random non-fact ids

Compression requires an LLM — memo only prints the prompt. Pass
--compressor CMD where CMD reads the prompt on stdin and prints one
summary line on stdout, e.g.:
  --compressor 'llama-cli -m model.gguf -p "$(cat)" ...'   (see below)
A trivially weak builtin ('head') exists for plumbing tests only —
it is NOT a valid experimental arm.

Subcommands:
  build  --out DIR [--facts 24 --noise 96]   write fixture files
  run    --arm A|B|C --fixture DIR --mem-dir DIR --compressor CMD
  probe  --mem-dir DIR --fixture DIR         fact-survival score

Survival probe: after the nap tree settles, grep every file in the
memory dir (LOG.txt + TREE*) for each fact's unique ZXQ- token.
Compressed facts can only live in summaries, so presence anywhere in
the store = survived.
"""
import argparse
import json
import os
import random
import re
import subprocess
import sys

MEMO = os.path.expanduser("~/.optmem/memo")
HERE = os.path.dirname(os.path.abspath(__file__))


def sh(args, env=None, inp=None, shell=False):
    e = dict(os.environ)
    if env:
        e.update(env)
    return subprocess.run(args, env=e, input=inp, shell=shell,
                          capture_output=True, text=True)


def build(args):
    rng = random.Random(42)
    os.makedirs(args.out, exist_ok=True)
    lines = []
    # Durable facts: unique unguessable tokens, spread through the log.
    for i in range(args.facts):
        tok = "ZXQ-F%03d" % i
        lines.append("project-%s uses token %s for auth"
                     % (chr(65 + i % 26), tok))
    # Noise: realistic-looking but fact-free agent memories.
    topics = ["deploy", "refactor", "review", "debug", "docs",
              "lint", "backup", "migrate"]
    for i in range(args.noise):
        t = topics[i % len(topics)]
        lines.append("%s-%d routine %s note, no lasting fact" % (t, i, t))
    rng.shuffle(lines)  # interleave: facts not clustered at the top
    # import requires non-decreasing dates: assign by final position.
    import datetime
    base = datetime.date(2026, 1, 1)
    lines = ["%s %s" % ((base + datetime.timedelta(days=i)).isoformat(), l)
             for i, l in enumerate(lines)]
    with open(os.path.join(args.out, "memories.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    toks = [l.split("token ")[1].split(" ")[0]
            for l in lines if "token ZXQ-" in l]
    # id of each fact = its line index in memories.txt
    pos = {t: next(i for i, l in enumerate(lines) if t in l) for t in toks}
    with open(os.path.join(args.out, "facts.json"), "w") as f:
        json.dump({"tokens": toks, "ids": pos}, f, indent=1)
    print("wrote %s (%d facts, %d noise)" %
          (args.out, len(toks), args.noise))


def memo(d, argv, env=None):
    return sh([MEMO] + argv, env=dict(env or {}, MEMORY_DIR=d))


def compress_all(mem_dir, compressor, env=None):
    """Drive the nap loop until pending() is empty. Returns prompts seen."""
    prompts = []
    for _ in range(10000):  # safety bound
        r = memo(mem_dir, ["nap"], env=env)
        out = r.stdout
        m = re.search(r"Compress memories #(\d+)-(\d+)", out)
        if not m:
            return prompts
        lo, hi = int(m.group(1)), int(m.group(2)) + 1
        prompts.append(out)
        if compressor == "head":
            # plumbing-only compressor: first 240 chars of body
            body = " ".join(" ".join(l for l in out.splitlines()
                                     if l.startswith("  #")).split())[:240]
            line = body or "compressed"
        else:
            c = sh(compressor, inp=out, shell=True)
            line = c.stdout.strip().splitlines()
            line = line[0][:270] if line else "compressed"
        r2 = memo(mem_dir, ["nap", "%d-%d" % (lo, hi - 1), line], env=env)
        if r2.returncode != 0:
            print("nap failed: %s" % r2.stderr, file=sys.stderr)
            return prompts
    return prompts


def run(args):
    fx = json.load(open(os.path.join(args.fixture, "facts.json")))
    fact_ids = sorted(set(fx["ids"].values()))
    os.makedirs(args.mem_dir, exist_ok=True)
    memo(args.mem_dir, ["init"])
    memo(args.mem_dir, ["import",
                        os.path.join(args.fixture, "memories.txt")])
    env = {}
    if args.arm == "B":
        marked = fact_ids
    elif args.arm == "C":
        n = sum(1 for _ in open(os.path.join(args.fixture,
                                             "memories.txt")))
        others = [i for i in range(n) if i not in fact_ids]
        random.Random(42).shuffle(others)
        marked = sorted(others[:len(fact_ids)])
    else:
        marked = []
    if args.arm != "A":
        env["MEMO_NAP_MARKERS"] = "1"
        with open(os.path.join(args.mem_dir, "USAGE.log"), "w") as f:
            for i in marked:
                f.write("2026-01-01\t%d\n" % i)
    prompts = compress_all(args.mem_dir, args.compressor, env=env)
    print("arm %s: %d compressions" % (args.arm, len(prompts)))


def probe(args):
    fx = json.load(open(os.path.join(args.fixture, "facts.json")))
    store = ""
    for fn in os.listdir(args.mem_dir):
        p = os.path.join(args.mem_dir, fn)
        if os.path.isfile(p):
            store += open(p, errors="replace").read()
    survived = [t for t in fx["tokens"] if t in store]
    print(json.dumps({"facts": len(fx["tokens"]),
                      "survived": len(survived),
                      "rate": round(len(survived) / len(fx["tokens"]), 3),
                      "lost": [t for t in fx["tokens"]
                               if t not in survived]}, indent=1))


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", required=True)
    b.add_argument("--facts", type=int, default=24)
    b.add_argument("--noise", type=int, default=96)
    b.set_defaults(fn=build)
    r = sub.add_parser("run")
    r.add_argument("--arm", choices="ABC", required=True)
    r.add_argument("--fixture", required=True)
    r.add_argument("--mem-dir", required=True)
    r.add_argument("--compressor", default="head")
    r.set_defaults(fn=run)
    p = sub.add_parser("probe")
    p.add_argument("--mem-dir", required=True)
    p.add_argument("--fixture", required=True)
    p.set_defaults(fn=probe)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
