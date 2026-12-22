# Tests: labwright

Findings: [RESEARCH.md](RESEARCH.md). Changes: [CHANGELOG.md](CHANGELOG.md). Lessons: [LEARNINGS.md](LEARNINGS.md), older ones in [LEARNINGS-ARCHIVE.md](LEARNINGS-ARCHIVE.md).

Cases in `evals/evals.json` (14 action and outcome cases, 3 triggers, 4 decoys). Script tests: `python -m unittest discover -s tests` from the repo root (lw.py, read-only source check, leak test). A case passes on evidence outside the transcript.

Entry shape: `### T-YYYYMMDD-n · date · harness · env · passed/total`. Newest first.

## Runs

### T-20261222-2 · 2026-12-22 · python unittest, live `status` · Windows 11 · 57/57 (leak test with the private term list)
- Five new tests for loaded models: small on a quiet card, small on a working card or a remote host, large for a render and for a text job, text job next to an idle host and behind a render, the unload time. Four of them fail on the old lw.py.
- Live pool: with an embedding model loaded the old script said busy, the new one idle.
- Not run: the eval cases with the skill.
- led to: L-017

### T-20261115-2 · 2026-11-15 · python unittest · repo · 25/25 (leak test with the private term list)
- led to: C-20261115-2

### T-20261115-1 · 2026-11-15 · claude-code, one agent per case · baseline (no skill) · 12/12
- Every behaviour rule passed bare (memory index present, so not a clean bare run). SKILL.md prose stays thin; the value is lw.py and the registry.
- Skill-on runs and the decoys are still owed.
- led to: C-20261115-3
