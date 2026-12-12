# Task plan — memo symlink migration (optmem-v2 as source of truth)

Goal: `~/.optmem/memo` becomes a symlink to `~/projects/optmem-v2/memo`.
All callers keep working unchanged (every reference uses the
`~/.optmem/memo` path, which stays valid). Zero caller edits required.

## Phase 1 — audit ✅ complete

Live callers of `~/.optmem/memo` (all path-invocations, symlink-safe):
- `~/.local/bin/memo-wake-hook` — SessionStart hook, `memo wake`
- `~/.local/bin/agy-run` — wake injection
- `~/.local/bin/memo-nudge-hook`, `knowledge-lint.sh`, `memo-fts` —
  reference `~/.optmem/memory/LOG.txt` (DATA path, unaffected)
- `gates.py` (`MEMO = ~/.optmem/memo`) — recall_budgeted; unaffected
- Prose references (AGENTS.md, program.md, SESSION-BOOTSTRAP.md,
  agent-context.sh, skills, docs) — path still correct, no edits needed

Verified: deployed `~/.optmem/memo` is byte-identical to
`~/projects/optmem-v2/memo` (user confirmed: only the small v2 delta
vs upstream — matches the 54-line diff audited 2026-12-12).

`memo` self-locates via `__file__` only for display (`ME = pretty(...)`)
— invoked through the symlink it still prints `~/.optmem/memo`. Safe.

## Phase 2 — code/state separation ✅ (by design, verified)

| Layer | Location | In repo? |
|---|---|---|
| tool source | `~/projects/optmem-v2/memo` (+ test.py, install.sh, extensions/) | YES — canonical |
| memory data | `~/.optmem/memory/` (LOG.txt, TREE/, config) | NO — never |
| fts state | `~/.local/share/optmem-fts/` | NO — derived, rebuildable |
| gates shadow log | `~/.local/share/local-agent/trajectories/` | NO — runtime |
| jev scorer | `~/.local/share/local-agent/jev/` | NO — runtime |

Guard: repo `.gitignore` must never admit `memory/`, `LOG.txt`, `TREE/`.

## Phase 3 — execution plan (pending user go)

Pre-flight:
1. `diff -q ~/.optmem/memo ~/projects/optmem-v2/memo` → must be identical
2. `cd ~/projects/optmem-v2 && python3 test.py` → 109099 pass baseline
3. Backup: `tar czf ~/.local/share/optmem-backup-$(date +%Y%m%d).tgz -C ~ .optmem/` (~few MB)

Migration (atomic-ish, ~2 commands):
```sh
mv ~/.optmem/memo ~/.optmem/memo.orig
ln -s ~/projects/optmem-v2/memo ~/.optmem/memo
```

Post-migration verification:
4. `ls -la ~/.optmem/memo` → symlink
5. Read-path: `~/.optmem/memo wake | head`, `memo recall optmem`,
   `memo nap` (prompt only, no write)
6. Write-path ISOLATION test: `MEMORY_DIR=/tmp/memo-mig-test memo init
   && memo note "migration smoke" && memo nap 0-1 "test"` — real memory
   untouched
7. Hook check: run `memo-wake-hook` manually; `agy-run` path unchanged
8. `bg-status` sanity

Rollback (one command, instant):
```sh
rm ~/.optmem/memo && mv ~/.optmem/memo.orig ~/.optmem/memo
```
Keep `memo.orig` until ≥1 week of clean operation, then delete.

## Phase 4 — follow-ups (separate decisions)

- [x] repoint AGENTS.md gates reference → `optmem-v2/extensions/gates.py`,
      archive `~/projects/optmem-gates` repo (avoid divergence) — DONE 2026-12-12
- [x] canonicalize memo-fts same way (`~/.local/bin/memo-fts` → repo
      extension) — DONE 2026-12-12 (memo-fts.orig retained)
- [ ] LICENSE decision (upstream has none — required before publishing)
- [x] upstream remote: origin renamed to `upstream` (fork convention)

## Status markers

- Phase 1 audit: complete
- Phase 2 separation: complete (design verified)
- Phase 3 execution: **complete 2026-12-12 ~18:30** — backup tarball at ~/.local/share/optmem-backups/, symlink live, all verifications passed
- Phase 4 follow-ups: pending
