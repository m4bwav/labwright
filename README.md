# labwright

![labwright banner](.github/images/banner.jpg)

Your local AI servers (ComfyUI, Ollama and similar) as one pool an agent can read: which host is up, idle or busy, where a model lives, which host should take a job (or which one to queue behind), and which drive can take a download while keeping a free-space floor.

It reads: HTTP GET requests and local read commands (`nvidia-smi` queries, disk usage). It never submits, cancels, restarts or downloads anything; the agent or another plugin runs the job. Two commands do more, and only when you ask for them: `free --apply` unloads models when nothing else is running, and `bench` loads a model, measures it and unloads it.

## Install

New to this? Start with [Getting started](https://github.com/m4bwav/labwright/wiki/Getting-Started): it walks through installing [Python 3.10+](https://github.com/m4bwav/labwright/wiki/Install-Python) and the plugin, step by step per OS.

```
/plugin marketplace add m4bwav/labwright
/plugin install labwright@labwright
```

Google Antigravity: `agy plugin install https://github.com/m4bwav/labwright`.

## Set up the registry

Copy `skills/labwright/hosts.example.json` to `hosts.json` in a private folder, set `LABWRIGHT_HOME` to that folder, and fill in your hosts (roles, services, GPU, model stores, floor). Then:

```
python skills/labwright/scripts/lw.py doctor
```

## Commands

| Command | What it answers |
|---|---|
| `hosts` | the registry, validated |
| `status [--json]` | each host idle, busy or down, with reasons (queue, loaded models, GPU load) |
| `where <model>` | which host has a checkpoint, LoRA or Ollama tag |
| `pick --role R [--model M] [--vram GB] [--batch]` | the idle host (or every idle host for a batch), or which busy host to queue behind |
| `place --size GB [--role R]` | which stores keep the floor after a download |
| `kvfit [MODEL...] [--kv TYPE]` | the largest context an Ollama model can have and still stay on the GPU, also with a quantized cache |
| `bench MODEL...` | tokens per second against a stored baseline: is this host slower than it was |
| `bench MODEL --parallel 1,2,4` | whether sending several jobs at once is faster on this host, and how many |
| `free --host H [--apply]` | whether it is safe to unload the models on a local host, and with `--apply` does it |
| `doctor` | status plus drift between the registry and what the probes see |

## Private notes

Your registry and anything that names your machines stay out of the repository. Keep them in the folder `LABWRIGHT_HOME` points to. The leak test reads a `leak-terms.txt` there and fails if any tracked file contains one of those terms; without the folder it skips.

## Tests

`python -m unittest discover -s tests` (no network; a local fake server plays ComfyUI and Ollama). Set `LABWRIGHT_HOME` first so the leak test runs instead of skipping.

## Keeping current

The skill is an evergreen unit: its research on the ComfyUI and Ollama read APIs and `nvidia-smi` is rechecked on a schedule, and `skills/labwright/CHANGELOG.md` records every change with its reason.

## License

MIT
