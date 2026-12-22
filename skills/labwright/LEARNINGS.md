# Learnings: labwright

Lessons behind [SKILL.md](SKILL.md) and lw.py. The first fifteen came from a harvest of one owner's agent notes; they are code or rules now and live in [LEARNINGS-ARCHIVE.md](LEARNINGS-ARCHIVE.md). Owner-specific lessons live in the private folder, not here. Findings: [RESEARCH.md](RESEARCH.md). Changes: [CHANGELOG.md](CHANGELOG.md). Test runs: [TESTS.md](TESTS.md).

Entry shape: `### L-NNN · date · title (code)`, then Trigger, Hypothesis, Rule, Evidence, Scope, Status.

### L-017 · 2026-12-22 · A rule about memory needs a size (`loaded-needs-a-size`)

- Trigger: `status` called a machine busy because an embedding model of 0.6 GB sat in Ollama. The card did nothing and had 12.7 GB free. Each embedding call did that for five minutes.
- Hypothesis: L-009 says a loaded model takes memory from a render. The code kept "loaded" and dropped "takes memory", so any model counted, for any kind of job.
- Rule: when a rule rests on an amount, test the amount. And ask what the job is: a text job can use a loaded model, a render cannot.
- Evidence: `lw.py status` on a live pool, 2026-12-22; [CHANGELOG.md](CHANGELOG.md), C-20261222-1.
- Scope: skill
- Status: active · helpful 0 · harmful 0 · last_confirmed 2026-12-22

### L-016 · 2026-11-21 · A free cloud card is a lane outside the pool (`kaggle-cloud-lane`)

- Trigger: Kaggle's free T4 (~30 GPU h/week) is a remote video lane outside the pool: `pick` cannot see it and it never holds local models.
- Hypothesis: the registry lists machines that answer on the network. A notebook service with a weekly quota does not, so it is easy to forget.
- Rule: When both PC video hosts are busy and the job is a draft, offer comfyui-gen `kaggle_video.py`; quota is per week, so say how much a batch will use.
- Evidence: comfyui-gen kaggle_video.py. This entry shared the number L-012 with another one until 2026-12-22.
- Scope: skill
- Status: active · helpful 0 · harmful 0 · last_confirmed 2026-11-21
