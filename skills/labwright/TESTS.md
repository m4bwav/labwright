# Tests: labwright

Cases in `evals/evals.json` (12 behaviour cases, 4 decoys). Script tests: `python -m unittest discover -s tests` from the repo root (lw.py, read-only source check, leak test). A case passes on evidence outside the transcript.

Entry shape: `### T-YYYYMMDD-n · date · harness · env · passed/total`. Newest first.

## Runs

### T-20261222-1 · 2026-12-22 · python unittest · repo · 65 of 66, 1 skipped (leak test skipped: no private term list)
- `bench --parallel`: 14 new tests, plus simulated servers over HTTP with known capacity. One at a time and at best, tok/s in total: 200 and 640 (8 slots, flattening from 4) gave `parallel`, 4 at once; 200 and 400 (2 slots) gave 2 at once; 40 and 44.8 (8 slots) and a single slot gave `serial`; a model 60% on the GPU gave `spill`. Two slots with a true 1.2x and 2x read 1.20x to 1.22x and 1.97x to 2.00x. A model loaded with keep_alive -1 was refused, and with `--force` kept it. Broken replies gave one line and exit 1.

### T-20261115-2 · 2026-11-15 · python unittest · repo · 25/25 (leak test with the private term list)

### T-20261115-1 · 2026-11-15 · claude-code, one agent per case · baseline (no skill) · 12/12
- Every behaviour rule passed bare (memory index present, so not a clean bare run). SKILL.md prose stays thin; the value is lw.py and the registry.
- Skill-on runs and the decoys are still owed.
