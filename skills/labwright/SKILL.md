---
name: labwright
description: "The user's local AI servers (ComfyUI, Ollama) as one read-only pool: which machine is up, idle or busy, where a model lives, which host takes a job or which to queue behind, which drive can take a download above the free-space floor, registry drift. lw.py status, where, pick, place, doctor. Use on 'which of my machines', 'is the GPU free', 'which server is idle', 'where is model X', 'where can this download go', 'are my AI servers up', 'check the pool'. Not for workflows (comfyui-gen), text offload (local-delegate), killing processes or waits (quirkwright), or music (musicwright)."
---

# Labwright

The pool of the user's own model servers, read live. Host facts live in the registry, never in this file.

## Step 0

1. Read `evergreen.json` (freshness, see Maintenance).
2. Registry: `$LABWRIGHT_HOME/hosts.json` (format: [registry](references/registry.md); start from `hosts.example.json`). Read `LEARNINGS-private.md` there too if it exists: owner rules about hosts and models. Nothing from that folder goes into this repository.

`LW` below means `python "<this folder>/scripts/lw.py"` (Python 3.10+, stdlib).

## Use

- Before quoting a host, a model list or a GPU as free: `LW status` (idle, busy, draining or down, with the reason; only an idle host is `ready`, since a port that answers is not ready for work). The registry is a dated snapshot; the probe is the truth.
- Where is a model: `LW where <name>`.
- Which host for a job: `LW pick --role image|video|music|llm|train [--model M] [--vram GB] [--batch]`. `run` names the idle host (every idle host for `--batch`: split the work across them); `queue` names the busy host to queue behind and wait on ([idle rules](references/idle.md)); `none` means nothing capable is up, or every busy host's queue is full (`idle.max_pending`): shed the job now and retry later rather than let it time out in a queue; say so, never swap in another source silently. To take a host out of rotation, set `"draining": true` on it in the registry: its running work finishes, `pick` sends it nothing new.
- Before a model download: `LW place --size GB` ([placement](references/placement.md)); then check the model's licence and gating.
- Picking num_ctx for an Ollama model on a GPU host: `LW kvfit MODEL` (loaded models when none named) prints KV KiB/token and the largest power-of-two context predicted to stay 100% on the GPU (`--budget` GB, default 14.5; `--kv q8_0` for a remote server with a quantized cache).
- Is a host slower than it should be (after a driver, Ollama or num_ctx change, or a model that feels slow): `LW bench MODEL... [--ctx N]` loads each model, measures decode and prefill tok/s on a fixed prompt (median of 3 after a warm-up), unloads it, and compares with the stored baseline: `spill` (under 100% GPU), `slow` (decode under 80% of baseline), `ok` or `new`; `--save` stores the baseline, unless heat slowed the card. On a local NVIDIA host a `slow` row says why: heat, the power supply, a lowered power limit, or none of them. It refuses while another model is loaded (`--force` to override); it is a GPU job, so check `LW status` first.
- Before sending one Ollama host several text jobs at once: `LW bench MODEL --parallel 1,2,4` runs the same mixed batch at each level and says `serial` (no clear gain from more at once, each job only waits longer for its first token), `parallel` with how many to send, or `noisy` (run again). A true gain near 1.2x can be missed, more so with short answers. It refuses while any model is loaded, this one too (`--force` keeps a loaded copy's context and keep_alive); a few minutes of GPU time, no baseline stored.
- Out of VRAM before a big job on a local host: `LW free --host H` (guard verdict), then `--apply`; it refuses while anything else runs ([probes](references/probes.md)).
- Scripts: put global `--json` first (`LW --json pick ...`) for `{ok, data, error}`, exit 0/1.
- New machine, hardware change, odd results or before updating ComfyUI or node packs: `LW doctor` (also warns on a stale node snapshot); record a hardware change in the registry and the shared environment file.

- Every capable host busy for hours and the job cannot wait: a rented cloud GPU (RunPod, Vast.ai; a 4090 about $0.45/h, user report 2026-11) is an overflow option only with the user's go-ahead, since it spends money. Run it as a batch loop: install weights once, push prompts and assets as one batch, notify on finish, stop (not destroy) the pod automatically, review, re-push retries.

lw.py only reads, except the guarded `free`. Running, waiting on, stopping or restarting anything is the caller's job; another session's server is never stopped or restarted ([probes](references/probes.md)). Out of memory on a shared server: `LW free`, wait or lighten the job. Starting a stopped Ollama: set `OLLAMA_MODELS` to the registry's store first, or its models vanish.

Neighbours: comfyui-gen runs image and video jobs; local-delegate offloads text to Ollama; quirkwright has real pids and wait loops (`qw.py wait`); musicwright and voicewright own their models.

## Maintenance

Evergreen unit: follows the Evergreen Protocol in the installed evergreen plugin; see [MAINTENANCE.md](MAINTENANCE.md). Files: [RESEARCH.md](RESEARCH.md), [CHANGELOG.md](CHANGELOG.md), [LEARNINGS.md](LEARNINGS.md) ([archive](LEARNINGS-ARCHIVE.md)), [TESTS.md](TESTS.md), `evals/evals.json`, `evergreen.json`, `harvest.json` (source lessons the cases cite).
