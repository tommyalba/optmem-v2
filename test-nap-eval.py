#!/usr/bin/env python3
"""Regression tests for nap-survival-eval.py — the bugs that voided arm A.

Bug -> invariant map:
  1. VACUOUS PROBE: probe() once grepped LOG.txt (append-only by design),
     so every fact 'survived' ~100% regardless of compression. Invariant:
     probe must distinguish raw-store survival from TREE-summary survival,
     and MUST be able to report summary loss (non-vacuous).
  2. SILENT COMPRESSOR FAILURE: compress_all() wrote the placeholder
     'compressed' when the compressor returned empty output — same
     silent-wrong-output class as the MEMORY_DIR void. Invariant: a
     failed compressor aborts the arm; no placeholder is ever written.
  3. NON-RESUMABLE RUN: run() re-imported unconditionally, dying on date
     ordering for any populated store. Invariant: re-running an arm on a
     populated store resumes (no duplicate import, LOG.txt unchanged).
  4. MARKER INTEGRITY (invariant-mining): arm B must mark exactly the
     fact ids; arm C must mark the same COUNT of non-fact ids — a
     placebo that accidentally marks facts would invalidate the contrast.
"""
import argparse
import json
import os
import shutil
import sys
import tempfile
from importlib.machinery import SourceFileLoader

HERE = os.path.dirname(os.path.realpath(__file__))
evl = SourceFileLoader("nap_survival_eval",
                       os.path.join(HERE, "nap-survival-eval.py")).load_module()

ok = fail = 0


def check(cond, msg):
    global ok, fail
    if cond:
        ok += 1
    else:
        fail += 1
        print("FAIL: " + msg)


def ns(**kw):
    return argparse.Namespace(**kw)


WORK = tempfile.mkdtemp(prefix="napeval-test-")
FX = os.path.join(WORK, "fixture")

# tiny fixture: fast with the 'head' plumbing compressor
evl.build(ns(out=FX, facts=4, noise=8))
fx = json.load(open(os.path.join(FX, "facts.json")))
fact_ids = set(fx["ids"].values())

MEMO = os.path.expanduser("~/.optmem/memo")


def store_files(d):
    out = []
    for root, _, files in os.walk(d):
        for f in files:
            out.append(os.path.join(root, f))
    return out


# ---- 1. probe is non-vacuous ---------------------------------------------
d1 = os.path.join(WORK, "m1")
evl.run(ns(arm="A", fixture=FX, mem_dir=d1, compressor="head"))
# capture probe output
import io, contextlib
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    evl.probe(ns(mem_dir=d1, fixture=FX))
res = json.loads(buf.getvalue())
check("raw_survival" in res and "summary_survival" in res,
      "probe lost the two-layer split: " + buf.getvalue())
check(res["raw_survival"] == 1.0,
      "raw survival should be ~1.0 (LOG.txt is append-only): %s" % res)
# 'head' compressor keeps only the first ~240 chars of each block body —
# with facts+noise interleaved, SOME facts should drop from summaries;
# the invariant is that the probe CAN express loss, i.e. the fields are
# real measurements, not a hardcoded 1.0.
check(0.0 <= res["summary_survival"] <= 1.0,
      "summary_survival out of range: %s" % res)
# a store with NO compressions at all must report summary_survival == 0:
d1b = os.path.join(WORK, "m1b")
os.makedirs(d1b, exist_ok=True)
evl.memo(d1b, ["init"])
evl.memo(d1b, ["import", os.path.join(FX, "memories.txt")])
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    evl.probe(ns(mem_dir=d1b, fixture=FX))
res0 = json.loads(buf.getvalue())
check(res0["summary_survival"] == 0.0 and res0["raw_survival"] == 1.0,
      "uncompressed store must show summary loss: %s" % res0)

# ---- 2. compressor failure aborts, no placeholder -------------------------
d2 = os.path.join(WORK, "m2")
os.makedirs(d2, exist_ok=True)
evl.memo(d2, ["init"])
evl.memo(d2, ["import", os.path.join(FX, "memories.txt")])
try:
    evl.compress_all(d2, "false")   # /usr/bin/false: rc=1, empty stdout
    aborted = False
except SystemExit as e:
    aborted = (e.code == 2)
check(aborted, "compress_all did not abort rc=2 on compressor failure")
# if it had continued, TREE would contain the placeholder 'compressed'
tree_txt = ""
tdir = os.path.join(d2, "TREE")
if os.path.isdir(tdir):
    for f in os.listdir(tdir):
        tree_txt += open(os.path.join(tdir, f), errors="replace").read()
check("compressed" not in tree_txt.replace("compressed notes", ""),
      "placeholder 'compressed' written despite compressor failure")

# ---- 3. resume: second run() does not duplicate the log ------------------
d3 = os.path.join(WORK, "m3")
evl.run(ns(arm="A", fixture=FX, mem_dir=d3, compressor="head"))
n1 = sum(1 for _ in open(os.path.join(d3, "LOG.txt"), "rb"))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    evl.run(ns(arm="A", fixture=FX, mem_dir=d3, compressor="head"))
check("resuming" in buf.getvalue(),
      "second run did not report resume: " + buf.getvalue())
n2 = sum(1 for _ in open(os.path.join(d3, "LOG.txt"), "rb"))
check(n1 == n2, "re-run changed LOG.txt: %d -> %d" % (n1, n2))

# ---- 4. marker integrity --------------------------------------------------
def marked_ids(d):
    p = os.path.join(d, "USAGE.log")
    ids = set()
    if os.path.exists(p):
        for line in open(p):
            parts = line.rstrip("\n").split("\t")
            if len(parts) == 2:
                ids.update(int(i) for i in parts[1].split(",") if i.isdigit())
    return ids

# arm B store was built above? No — build fresh B and C stores (head is
# fine; markers are written before compressions).
dB = os.path.join(WORK, "mB")
evl.run(ns(arm="B", fixture=FX, mem_dir=dB, compressor="head"))
mb = marked_ids(dB)
check(mb == fact_ids,
      "arm B markers != fact ids: marked=%s facts=%s" % (sorted(mb), sorted(fact_ids)))
dC = os.path.join(WORK, "mC")
evl.run(ns(arm="C", fixture=FX, mem_dir=dC, compressor="head"))
mc = marked_ids(dC)
n_total = sum(1 for _ in open(os.path.join(FX, "memories.txt"), "rb"))
check(len(mc) == len(fact_ids) and not (mc & fact_ids),
      "arm C placebo markers wrong: %d ids, overlap=%s"
      % (len(mc), sorted(mc & fact_ids)))
check(len(mc) <= n_total, "arm C marked more ids than memories exist")

# ---- 5. adversarial fixture ------------------------------------------------
# --adversarial must still produce probe-compatible facts: every fact
# token extractable via the "token ZXQ-" convention, and ZXQ-N### decoys
# must never collide with a fact token (probe does substring matching).
FXA = os.path.join(WORK, "fixture-adv")
evl.build(ns(out=FXA, facts=4, noise=8, adversarial=True))
fxa = json.load(open(os.path.join(FXA, "facts.json")))
check(len(fxa["tokens"]) == 4, "adversarial build lost facts: %s"
      % fxa["tokens"])
mems = open(os.path.join(FXA, "memories.txt")).read()
check(all("token " + t in mems for t in fxa["tokens"]),
      "adversarial fact token not in 'token <tok>' form")
decoys = [l for l in mems.splitlines() if "ZXQ-N" in l]
check(len(decoys) == 4, "adversarial decoy count wrong: %d" % len(decoys))
check(not any(t in l for l in mems.splitlines() if "ZXQ-N" in l
              for t in fxa["tokens"]),
      "decoy line contains a fact token")
# every memories.txt line still carries a parseable "token ZXQ-F" fact or
# is noise/decoy — facts.json ids must point at real lines
check(all(isinstance(i, int) for i in fxa["ids"].values()),
      "adversarial facts.json ids not ints")

shutil.rmtree(WORK, ignore_errors=True)
print("\n%d passed, %d failed" % (ok, fail))
sys.exit(1 if fail else 0)
