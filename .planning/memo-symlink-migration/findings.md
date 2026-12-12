# Findings — memo symlink migration

## 2026-12-12 — audit results

- Deployed `~/.optmem/memo` == `optmem-v2/memo` byte-identical.
  User confirmed only the small v2 delta vs upstream (matches the
  54-line nap_prompt diff: _boundary_hints + clause grammar + range
  tags + recall-merge instruction).
- ALL live callers invoke the `~/.optmem/memo` PATH — symlink keeps
  every one working with zero edits. This is why symlink > path edits.
- `memo` uses `__file__` only for display text; through the symlink it
  still prints `~/.optmem/memo` — hook output unchanged.
- gates.py `MEMO=` constant and memo-fts `LOG=` path both resolve
  through unchanged paths.
- Divergence risk identified: `extensions/gates.py` + `extensions/
  memo-fts/` are COPIES; live canonicals remain `~/projects/
  optmem-gates/gates.py` (AGENTS.md-referenced) and `~/.local/bin/
  memo-fts`. Phase 4 repoint needed or copies drift.
- `~/.optmem/` contains: memo, memory/ (LOG.txt+TREE+config), stale
  __pycache__. Backup = whole dir tarball, few MB.
- MEMORY_DIR env override exists — write-path verification can run
  against /tmp without touching real memory.
