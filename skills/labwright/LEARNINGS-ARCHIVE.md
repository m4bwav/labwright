# Learnings archive: labwright

Lessons that became code or rules in [SKILL.md](SKILL.md). Active ones are in [LEARNINGS.md](LEARNINGS.md). Findings: [RESEARCH.md](RESEARCH.md). Changes: [CHANGELOG.md](CHANGELOG.md). Test runs: [TESTS.md](TESTS.md). Harvest numbers in brackets.

### L-001 · 2026-11-15 · split batch idle hosts (`split-batch-idle-hosts`)

- Trigger: Queueing a batch behind a busy host while another sits idle wastes hours.
- Rule: `pick --batch` names every idle host; one runner per host on disjoint items.
- Evidence: image-generation skill learnings [2]
- Status: promoted: `pick --batch`

### L-002 · 2026-11-15 · any host order and say down (`any-host-order-and-say-down`)

- Trigger: When the needed host is down, a silent fallback to another source or a smaller model gives the wrong result.
- Rule: `pick` returns `none` with the reason; say so.
- Evidence: image-generation skill [5, 6]
- Status: promoted: `pick`, SKILL.md

### L-003 · 2026-11-15 · record hardware changes (`record-hardware-changes`)

- Trigger: A GPU swap sat unrecorded for months while skills reasoned about the old card.
- Rule: `doctor` flags registry drift; update the registry and the shared environment file.
- Evidence: environment profile, music skill learnings [10]
- Status: promoted: `doctor`

### L-004 · 2026-11-15 · probe before model list (`probe-before-model-list`)

- Trigger: Served model lists drift (auto-updates, other sessions' pulls).
- Rule: `status` and `where` probe live; the registry is a dated snapshot.
- Evidence: text-offload skill learnings [12, 15]
- Status: promoted: `status`, `where`

### L-005 · 2026-11-15 · licence and gating first (`licence-and-gating-first`)

- Trigger: Gated or restrictively licensed weights waste a download.
- Rule: Check licence and gating before `place`.
- Evidence: image-generation skill learnings [16]
- Status: promoted: references/placement.md

### L-006 · 2026-11-15 · disk floor (`disk-floor`)

- Trigger: A download is fine without asking while the drive keeps the floor after it.
- Rule: `place --size`, floor from the registry.
- Evidence: agent memory [20]
- Status: promoted: `place`

### L-007 · 2026-11-15 · models env before serve (`models-env-before-serve`)

- Trigger: Starting `ollama serve` without OLLAMA_MODELS hides existing models.
- Rule: Record the store path in the registry; set the variable before serving.
- Evidence: text-offload skill learnings [23]
- Status: promoted: SKILL.md

### L-008 · 2026-11-15 · queue behind busy (`queue-behind-busy`)

- Trigger: A busy shared server is not a stop point; waiting on one pid misses other sessions' jobs.
- Rule: `pick` returns `queue`; wait until the queue and GPU are idle, with a deadline.
- Evidence: agent memory [28, 30]
- Status: promoted: `pick`, references/idle.md

### L-009 · 2026-11-15 · empty queue not free gpu (`empty-queue-not-free-gpu`)

- Trigger: Training and scripts hold the GPU outside the queue; a loaded Ollama model takes VRAM from renders.
- Rule: Busy also on GPU load and loaded Ollama models.
- Evidence: image-generation skill learnings [29, 35]
- Status: promoted: `status`, references/idle.md

### L-010 · 2026-11-15 · idle definition (`idle-definition`)

- Trigger: Down is never idle; read idle twice before an unattended start.
- Rule: references/idle.md.
- Evidence: idle-watcher docs [31]
- Status: promoted: references/idle.md

### L-011 · 2026-11-15 · wait needs fail and deadline (`wait-needs-fail-and-deadline`)

- Trigger: Success-only waits hang and leave the GPU idle.
- Rule: quirkwright `qw.py wait`.
- Evidence: agent memory [36, 37]
- Status: promoted: references/idle.md

### L-012 · 2026-11-15 · never restart shared (`never-restart-shared`)

- Trigger: Restarting or killing by image name ended other sessions' servers.
- Rule: lw.py has no write or process control (tested); the agent stops only what it started, by pid.
- Evidence: several skills [41, 45, 50]
- Status: promoted: SKILL.md, tests/test_lw.py

### L-013 · 2026-11-15 · 127 not localhost (`127-not-localhost`)

- Trigger: localhost can cost seconds per call on IPv6-first hosts.
- Rule: Registry URLs use 127.0.0.1.
- Evidence: environment profile [44]
- Status: promoted: references/probes.md

### L-014 · 2026-11-15 · vram held is not load (`vram-held-is-not-load`)

- Trigger: An idle ComfyUI holds most of the card's memory in cached weights at 0% load, and on Windows nvidia-smi lists desktop apps as processes.
- Rule: Busy is decided by load, queue and loaded models, not memory held or process count.
- Evidence: first real run
- Status: promoted: `status`

### L-015 · 2026-11-21 · up is not ready (`up-is-not-ready`)

- Trigger: A port that answers is not a host ready for work: one being drained or with a long queue makes callers discover overload by timing out.
- Rule: `ready` only when idle and not draining; `idle.max_pending` makes `pick` shed instead of queue.
- Evidence: Nygard, Release It! ch. 13, ch. 5 "Handshaking"
- Status: promoted: `status`, `pick`

## Not taken

Not taken (owned by neighbours): HF download habits [24], Manager installs [25], empty extra_model_paths crash [27], VRAM unload [33], Ollama cold-load 500 [34], watchdogs [38], start-command fixes [40-43], msys pids and reboot checks [46, 47].
