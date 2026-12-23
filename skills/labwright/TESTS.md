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

### T-20261222-1 · 2026-12-22 · python unittest · repo · 60 of 61, 1 skipped (leak test skipped: no private term list)
- `bench --parallel`: 9 new tests, plus simulated servers over HTTP with known capacity, three runs each. One slot (at 2,3, 1,2,4, 1,3 and 1,7, with `--predict` 16, 32 and 128, with cheap and with costly prompts) gave `serial`, once `noisy`, never `parallel`. Two slots, a true 2x gave 2 at once at 1.90x to 1.99x (1.85x to 1.87x with 16-token answers; with costly prompts and 16-token answers the advice was 4 at once), a true 1.2x gave 1.17x to 1.20x. With longer pauses between jobs an independent check of the same kinds of servers got `serial` once in three for the 1.2x and 1.17x to 1.77x for the 2x with 16-token answers. A reply without usable server times is an error. Eight slots flattening from 4 gave 4 at once in three of three, but level 4 reaches only 92 to 94% of level 8 and the bar is 90%, so 8 can come out too. A true 1.12x gave `serial`; a model 60% on the GPU gave `spill`. A loaded model was refused, and with `--force` kept its keep_alive and context. Broken replies gave one line and exit 1.
- led to: C-20261223-1

### T-20261115-2 · 2026-11-15 · python unittest · repo · 25/25 (leak test with the private term list)
- led to: C-20261115-2

### T-20261115-1 · 2026-11-15 · claude-code, one agent per case · baseline (no skill) · 12/12
- Every behaviour rule passed bare (memory index present, so not a clean bare run). SKILL.md prose stays thin; the value is lw.py and the registry.
- Skill-on runs and the decoys are still owed.
- led to: C-20261115-3
