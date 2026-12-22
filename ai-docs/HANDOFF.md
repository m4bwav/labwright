# Handoff: labwright

State (2026-12-22): 0.7.2. `status` and `pick` weigh a loaded Ollama model by its size and by the job; the endpoints were checked against ComfyUI 0.49.0 and Ollama 0.40.25. Set LABWRIGHT_HOME before the tests: the leak test skips without it. The writes are lw_free.py (only with `--apply`) and lw_bench.py (loads and unloads the model it measures); lw.py stays read-only.

Next:
1. Run the action and outcome cases with the skill, one agent each. The bare model passed all twelve old ones on 2026-11-15; `small-model-loaded` and `text-job-on-loaded-host` are new.
2. comfyui-gen does not yet write score_data/runs.jsonl ({model, peak_vram_gb}); once it does, set runs_file in the private registry.
3. Later: let the idle watcher and the text-offload skill read the registry.
