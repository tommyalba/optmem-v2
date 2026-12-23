# OptMem v2 — protocol-layer extensions for permanent agent memory

> OptMem v2 is a fork of [OptMem](https://github.com/VictorTaelin/OptMem)
> by **Victor Taelin** — "permanent memory for AI agents: a 426-token
> prompt, a script, plug and play." Upstream provides the substrate;
> this fork adds a protocol layer, an admission gate, and a derived
> recall index — each independently reversible, each gated on evidence.

## Design thesis

We evaluated five agent-memory engines (amem, longmemory, memory-os
lexical+semantic, okf-agent-memory, and OptMem itself) on a real
personal corpus of ~256 memories with replayed agent-issued queries.

**Finding: at lexical retrieval level, all engines cluster within
~0.07 recall@1 of each other.** Engine choice is near-arbitrary; the
differentiators are *protocol features* — provenance, admission
control, claim status, consolidation structure, forgetting — not
retrieval algorithms.

So OptMem v2 does not replace the substrate. It keeps the append-only
log + power-of-two summary tree and adds five layers:

```
LOG.txt + TREE          substrate (upstream, unchanged)
        │
   ┌────┴─────────────────────────────────────────┐
   │ recall      memo recall <regex>  (native)    │ exact, instant,
   │             memo-fts search     (extension/) │ BM25-style NL recall
   │             --semantic           (opt-in)    │
   ├──────────────────────────────────────────────┤
   │ admission   extensions/gates.py              │ deterministic
   │             admit --jev  (advisory)          │ pre-check + typed
   │             [fact]/[decision]/[inference]/   │ notes
   │             [correction]/[skill]/[episode]   │
   ├──────────────────────────────────────────────┤
   │ provenance  src: pointers in notes           │ memory → source
   │             #lo-hi range tags in TREE        │ intra-tree links
   │             summaries (SHIPPED in nap_prompt)│
   ├──────────────────────────────────────────────┤
   │ structure   nap_prompt clause grammar        │ SHIPPED: boundary
   │             + semantic-boundary hints        │ hints, ';' clauses,
   │             (SHIPPED)                        │ #lo-hi tags
   ├──────────────────────────────────────────────┤
   │ forgetting  decay / staleness policy         │ DESIGNED, gated on
   │             (not built)                      │ corpus scale
   └──────────────────────────────────────────────┘
```

### Why this shape

1. **Retrieval is solved cheaply.** A derived FTS5 index over the log
   closes the measured NL-query gap (word-fallback r@1 ≈ .13 →
   engine-class ≈ .87) with <1ms latency, zero services, and no second
   writable store. Semantic search (embedded vectors) measured a
   recall@5 gain but at ~500× latency plus an API dependency — opt-in
   only, not default.
2. **The real gaps are protocol, not algorithm.** Provenance pointers,
   admission trust tiers, and claim status are conventions plus small
   tooling — the same three upgrades identified independently across
   SoMem, BECOS, and dsh-memory — none requiring their full stacks.
3. **Every layer is reversible.** Conventions cost bytes; the derived
   index is deletable in one command; nothing touches `LOG.txt`/`TREE`
   semantics. Rejected options (second writable stores, variable-length
   segments) carry explicit reopen-triggers.

## Evidence base

- **Engine evaluation** ([memory-eval](https://github.com/tommyalba/memory-eval), separate repo): 5 engines ×
  synthetic + real-corpus replay, recall@k / MRR / latency. Result:
  lexical cluster .80–.87 r@1; semantic adds r@5 headroom only.
- **Consolidation ablation** ([optmem-eval](https://github.com/tommyalba/optmem-eval), separate repo): the
  boundary-hint + clause-grammar nap prompt vs ablated variants on a
  fixture with known topic boundaries — boundary purity, fact
  retention, cost.
- **Production dogfooding**: this protocol runs a live fleet of agents;
  every layer above marked SHIPPED is in daily use.

## Prior work

OptMem sits in a growing agent-memory literature. The layers map to:

- **Tiered memory + OS-style management** — MemGPT
  ([arXiv:2310.08560](https://arxiv.org/abs/2310.08560)); sleep-time /
  offline consolidation — Letta
  ([arXiv:2504.13171](https://arxiv.org/abs/2504.13171)).
- **Memory streams & generative recall** — Generative Agents
  ([arXiv:2304.03442](https://arxiv.org/abs/2304.03442));
  MemoryBank forgetting curves
  ([arXiv:2305.10250](https://arxiv.org/abs/2305.10250)).
- **Agentic/self-organizing memory** — A-MEM
  ([arXiv:2502.12110](https://arxiv.org/abs/2502.12110)); Mem0
  ([arXiv:2504.19413](https://arxiv.org/abs/2504.19413)); Zep/Graphiti
  temporal knowledge graphs
  ([arXiv:2501.13956](https://arxiv.org/abs/2501.13956)).
- **Evidence-linked memory** — SoMem ([arXiv:2611.11929](https://arxiv.org/abs/2611.11929)), BECOS ([arXiv:2611.40983](https://arxiv.org/abs/2611.40983): typed claims with
  provenance and proposed/adopted/tested status), dsh-memory ([GitHub](https://github.com/FuRongJun-1999/dsh-memory): layered
  admission gates), MemoDroid ([arXiv:2611.41444](https://arxiv.org/abs/2611.41444): episodic/reflective/strategic layers),
  MemoryBear ([GitHub](https://github.com/SuanmoSuanyangTechnology/MemoryBear): strength-decay forgetting), GistPilot ([arXiv:2611.40860](https://arxiv.org/abs/2611.40860): always-on gist +
  gated retrieval).
- **Boundary-first admission** — GAPMem ([arXiv:2612.05422](https://arxiv.org/abs/2612.05422): preference memory
  formation with explicit-vs-implicit distinction; retrieval checks
  applicability before activating a preference — maps to our admission
  gate: a memory should carry its scope/evidence, not just content;
  `scope:`/`applies:` declarations implemented in gates.py admit —
  substitutes for a missing type prefix, never rescues typed penalties).
- **Structural compression** — E2Mem ([arXiv:2612.05645](https://arxiv.org/abs/2612.05645): semantic-boundary-aware summary
  structure; Option A implemented here as prompt-level hints, Options
  B/C deferred pending measurement).
- **Episodic evidence stores** — DeepTutor Dynamic Personal Memory
  ([arXiv:2604.26962](https://arxiv.org/abs/2604.26962)): permissive
  capture of every interaction into per-episode trace trees (session
  summary → planning units → execution records), densely embedded and
  queried through a small retrieval toolkit by specialized memory agents
  that synthesize a derived profile. The interesting contrast: OptMem's
  binary tree is a *compression* structure over durable facts, while a
  trace forest is an *evidence* structure over episodic history — the two
  can coexist (durable facts here, episodic evidence there) rather than
  compete. Its permissive-capture/gated-synthesis split is also a
  documented alternative to write-time admission gates.

## Repository layout

```
memo                  the tool (fork of upstream; v2 delta in nap_prompt)
test.py               upstream test suite
install.sh            upstream installer (writes ~/.optmem/memo)
extensions/
  gates.py            admission pre-check: deterministic heuristics +
                      optional jev scoring; advisory, never blocks
  memo-fts/           derived FTS5 recall index over LOG.txt
                      (memo-fts script + vendored local_memory.py
                      from memory-os; semantic mode opt-in)
ARCHITECTURE.md       this document
```

## Upstream relationship

- Fork point: upstream `main` @ `1fb164c`.
- v2 delta so far: one commit (`eb055e5`) touching only `nap_prompt`
  and adding `_boundary_hints()` — mergeable, no upstream files
  otherwise modified.
- Merge policy: pull upstream periodically; the delta is confined to
  prompt construction, minimizing conflict surface.
- `install.sh` installs upstream `memo`; for v2, copy this repo's
  `memo` to `~/.optmem/memo` (or `MEMORY_DIR`-aware equivalent).

## Status

| Layer | State |
|---|---|
| recall (regex) | shipped (upstream) |
| recall (memo-fts) | shipped |
| recall (semantic) | opt-in, needs embedding env |
| admission (gates.py) | shipped, advisory; typed-note heuristics live |
| provenance (`src:`) | convention, documented |
| structure (clause grammar + hints) | shipped in `nap_prompt` |
| forgetting | designed, gated on corpus scale |

## Limitations

- The engine evaluation is a personal-corpus study, not a public
  benchmark; absolute numbers won't transfer, the *clustering* finding
  is the claim.
- Boundary hints are lexical (adjacent-word Jaccard) — cheap and
  honest about being heuristic; a learned boundary detector is future
  work.
- No forgetting yet: fine at hundreds of memories, unexamined at
  tens of thousands.
- `gates.py` requires the optional `jev` scorer for full function;
  deterministic heuristics work standalone.
