# Changelog: labwright

Every change to [SKILL.md](SKILL.md) and the scripts, with the reason. Newest first. Findings: [RESEARCH.md](RESEARCH.md). Lessons: [LEARNINGS.md](LEARNINGS.md) and their [archive](LEARNINGS-ARCHIVE.md). Test runs: [TESTS.md](TESTS.md).

<!-- harvestwright: al-5060ti-bench https://insiderllm.com/guides/ (GPU benchmark guide) tier - 2026-12-03 -->
<!-- harvestwright: al-kv-cache https://insiderllm.com/guides/kv-cache-optimization-guide/ tier - 2026-12-03 -->
<!-- harvestwright: al-num-ctx-overflow https://insiderllm.com/guides/num-ctx-vram-overflow-slow-inference/ tier - 2026-12-03 -->

### C-20261225-2 · 2026-12-25 · 0.9.0 · `kvfit` knows a quantized KV cache
- because: R-20261225-1. `kvfit` took every cache for f16. On a server with `OLLAMA_KV_CACHE_TYPE=q8_0` it gave granite4.2:8b 32768 tokens where 65536 stay on the GPU.
- files: skills/labwright/scripts/lw_kvfit.py, skills/labwright/scripts/lw.py, SKILL.md, references/registry.md, RESEARCH.md, tests/test_kvfit.py, version fields
- The type comes from `--kv f16|q8_0|q4_0`, from `kv_cache` on the Ollama service in the registry, or for the local host from this machine's variable; else f16 as before. The line names the type and where it came from; `hosts` reports a type that does not exist.
- A loaded model's size counts only when it is at least 80% of the estimate: a size taken under another type gave a base of 0.13 GB. `--budget` 0 or less is refused.

### C-20261225-1 · 2026-12-25 · 0.8.1 · `bench` refuses a context that cuts its prompt
- because: `bench --ctx 0` printed a prefill speed measured on 3 tokens, and `--ctx 512` one measured on 258 of 714 (qwen3:8b, 2026-12-25). `--save` would have kept it as the baseline.
- files: skills/labwright/scripts/lw_bench.py, tests/test_bench.py, version fields
- A run whose prompt was cut is an error with the number of tokens read, and is never saved. `--ctx`, `--runs` and `--predict` below 1 are refused: `--runs 0` crashed, `--predict 0` or less sets no limit.

### C-20261223-1 · 2026-12-23 · 0.8.0 · `bench --parallel`: how many requests at once an Ollama host really serves
- because: R-20261222-1. `bench` measured one request at a time. A server with one slot only queues the rest, so nobody could tell whether sending several jobs at once helps.
- files: skills/labwright/scripts/lw_sweep.py (new), skills/labwright/scripts/lw.py, SKILL.md, RESEARCH.md, TESTS.md, tests/test_sweep.py (new), version fields
- `lw.py bench MODEL --parallel 1,2,4` sends the same mixed batch at each level and prints the output tokens per second of the whole host, the wait for the first token and the speed of one job. Its verdict is `serial`, `parallel` with how many to send, `spill`, `noisy` or `failed`. Each job is weighed by the server time it took alone. It refuses while a model is loaded, `--force` leaves a loaded copy's settings alone, and it stores no baseline.

### C-20261222-2 · 2026-12-22 · 0.7.3 · the help explains every command
- because: an agent that starts with `lw.py --help` saw 9 names and had to guess, or read the whole skill.
- files: skills/labwright/scripts/lw.py, tests/test_help.py (new), version fields
- `lw.py --help` says what each of its 9 commands does. Six of the nine had only their name there.

### C-20261222-1 · 2026-12-22 · 0.7.2 · a small loaded model no longer makes a quiet machine busy
- `status` and `pick`: Ollama models under 2 GB together do not count as busy while the local card is quiet. For `pick --role llm` a host with only a loaded model is usable. A loaded model shows when it unloads, or that it never does.
- [references/idle.md](references/idle.md): how to notice that ComfyUI restarted and lost the job. [references/placement.md](references/placement.md): Ollama's conversation cache on Apple silicon takes up to 10% of the disk.
- The README lists `free`, `kvfit` and `bench` and no longer says that nothing is ever unloaded.
- because: R-20261222-2, L-017

### C-20261212-1 · 2026-12-12 · 0.7.1 · Qwen4 on a 12 GB card, leak test passes
- RESEARCH R-20261212-1: Qwen4-35B-A3B on a 12 GB card with MoE offload, IQ4_XS over IQ3 (harvest rd-qwen4-local, a Reddit post; not run here). R-20261207-1 rows name the card class instead of the model, so the leak test passes again.

### C-20261203-3 · 2026-12-03 · 0.7.0 · bench
- lw.py bench MODEL... [--host H] [--ctx N] [--runs 3] [--predict 128] [--tol 0.2] [--save] [--force]: decode and prefill tok/s per Ollama model on a fixed ~700-token prompt (a nonce per run defeats the prefix cache, one warm-up not counted, unload after), the GPU share from /api/ps, and a verdict against the baseline in LABWRIGHT_HOME/bench.json (spill, slow, ok, new); in scripts/lw_bench.py because it loads models; refuses while another model is loaded.
- because: technique harvest al-5060ti-bench (2026-12-03): published card benchmarks had no repeatable local counterpart; measured llama3.1:8b 79.7 tok/s at ctx 4096 and 24.4 tok/s (spill, 63% GPU) at 131072; held-out granite4.2:8b 70.8 decode / 3094 prefill where an ad-hoc request read 253 prefill. Idea only, our own code.

### C-20261203-2 · 2026-12-03 · 0.6.0 · kvfit
- lw.py kvfit [MODEL...] [--host H] [--budget GB]: per loaded or named Ollama model, f16 KV KiB/token from /api/show (sliding-window layers as fixed cost), the size at num_ctx 4096 (measured from /api/ps or estimated from the weights) and the largest power-of-two context with base + 1.1 x KV/token x (ctx - 4096) under the budget; in scripts/lw_kvfit.py because /api/show is a POST.
- because: technique harvest al-kv-cache (2026-12-03): the estimate matched Ollama's size within about 10% on llama3.1:8b and granite4.2:8b (fits 65536 and 32768 on a 16 GB card); held-out gemma4:12b predicted 10.7 GB at 131072 and used about 10.9 GB, 100% on the GPU. Idea only, our own code.

### C-20261203-1 · 2026-12-03 · 0.5.0 · split models are marked
- lw.py status: each loaded Ollama model shows `gpu=NN% ctx=N` (size_vram/size and context_length from /api/ps), and a host with any model under 100% is marked `(degraded)` with a CPU/GPU split reason; JSON gains `loaded_detail` and `degraded`.
- because: technique harvest al-num-ctx-overflow (2026-12-03): a large num_ctx silently splits layers to the CPU (measured 63% on the GPU and about 3x slower on a 16 GB card); idea only, our own code.

### C-20261121-1 · 2026-11-21 · 0.4.0 · draining, ready, shedding
- lw.py: `draining` host state from a registry flag (up, never ready, skipped by `pick`), a `ready` field (idle and not draining), `idle.max_pending` so a full queue makes `pick` shed the job (`none`) instead of queueing it, registry `schema_version` checked by `validate`.
- because: Nygard, Release It! 2nd ed., ch. 13 "Phases of Deployment" (health check means ready, draining), ch. 5 "Handshaking" and "Shed Load", ch. 14 "Breaking API Changes" (version the format).

### C-20261120-1 · 2026-11-20 · 0.3.1 · rented cloud GPU as overflow
- SKILL.md: rented cloud GPU as a paid overflow option with a batch-and-auto-stop loop, user's go-ahead first.
- because: technique harvest of an r/aivideomaking thread (2026-11-20).

### C-20261118-1 · 2026-11-18 · 0.3.0 · guarded free, JSON envelope
- Harvest ct10: guarded `lw.py free` in lw_free.py (unload Ollama keep_alive 0, then ComfyUI /free, only when queues are empty, load is low and no foreign GPU process holds memory; idea from Comfy-Org/comfy-mcp's VRAM handoff); global `--json` envelope {ok, data, error} with exit 0/1 on every subcommand (idea from Comfy-Org/comfy-cli, GPL-3.0, no code copied); `pick --model` reads measured peak VRAM from the registry's `runs_file` (idea from Comfy-Org/comfyui-benchmark, GPL-3.0, idea only); `doctor` warns when the newest ComfyUI-Manager snapshot is older than the newest custom node pack (comfy-cli snapshots); status shows GPU temperature and power (idea from ComfyUI-MemoryVisualization, no licence, idea only).
- because: technique-harvest ct10 adopted these rows.

### C-20261115-2 · 2026-11-15 · 0.2.0 · first public release
- First public release: held VRAM on idle hosts is reported, pick adds --vram notes when a job will not fit, README with banner, SECURITY.md, version in the marketplace and evergreen.json.
- because: the owner ruled labwright public with a private sidecar.

### C-20261115-1 · 2026-11-15 · 0.1.0 · first version
- First version: lw.py (hosts, status, where, pick, place, doctor), registry format, idle rules, placement, probes, unit and leak tests.
- because: one read-only view of the user's model servers replaces host facts copied into several skills.

### C-20261115-3 · 2026-11-15 · unreleased · shared-server rules
- SKILL.md: shared-server OOM goes to /free, wait or a lighter job; starting Ollama sets OLLAMA_MODELS first.
- because: the with-skill eval pass found never-restart-others and ollama-models-env passed only on model priors.
