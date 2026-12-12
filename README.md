# V6 Classic

V6 Classic is an open-source Windows workspace for running AI models on your PC. It includes the original V6 desktop interface, a local chat backend, and optional media, voice, and automation tools.

## Install

[Download V6 Classic for Windows](https://github.com/Lukesgaming2011/v6-classic/releases/latest)

1. Extract the full Windows ZIP and open **V6.exe**. Install Python 3.12 for Windows with the `py` launcher if setup asks for it.
2. In **Install**, pick **Qwen2.5 0.5B Instruct** (491 MB) for a quick test or **Qwen2.5 1.5B Instruct** (1.12 GB) for a larger starter model.
3. Click **Install selected model**. Setup installs the desktop dependencies, downloads and verifies a Windows x64 CPU runtime and your chosen model, then selects it for this checkout.
4. Click **Open V6** and send a message. Use **Setup V6.cmd** to reopen setup later.

The initial downloads require internet access. Chat runs on your PC afterward. You can add a different GGUF under **Settings → Models** or install optional components in the **Advanced** setup tab.

![Graphical Windows installer with the two starter model choices](docs/screenshots/installer.jpg)

![V6 Classic desktop workspace with a sample chat, media player, and composer](docs/screenshots/workspace.jpg)

## What it does

- Streams replies from local models and supports saved or temporary chats, projects, and file attachments.
- Offers optional image generation, dictation, speech playback, and model-aware media input.
- Shows playback from supported Windows media apps and timed lyrics when available. Optional integrations cover NAS libraries, media downloads, and phone mirroring.
- Includes memory, reusable tools, and learning features. Conversation-only mode is the desktop default. You can change tool access in Settings.

Each installation keeps its own chats, models, and settings. Device integrations and optional runtimes are configured on the machine where they are used. See the [desktop feature guide](docs/beta-ui.md) for requirements and availability.

## Set up a fresh checkout on Windows

From the V6 directory, use the Python 3.12 Windows launcher to create a local environment:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements/beta.txt
.\.venv\Scripts\python.exe scripts/beta_ui.py
```

This starts the browser interface. Use **V6.exe** for the native WebView2
window. Run `./scripts/build_desktop.ps1` in PowerShell to compile the launcher
from source, or use **Setup V6.cmd** directly.
For local inference and the CLI, install `requirements.txt` in that environment
and use a `llama-cpp-python` build that supports your model and GPU. The default
multimodal model also needs `Gemma4ChatHandler` support and a matching GGUF
projector. Add an existing GGUF under **Models** in Beta, or place the model
and projector in `models/` for the default CLI setup. Run the CLI with
`.\.venv\Scripts\python.exe "Gemma 4 multimodel.py"`.

Copy [config.example.json](config.example.json) to `config.json` if you want
custom defaults. Use **Settings → NAS** for your own NAS connections. Set
`paths.network_dir` in local config to use a default network transfer destination
(such as `Z:\\` in JSON), or supply a destination with each transfer. Set
`paths.nas_music_dir` to enable matching tracks against your NAS music folder.
Optional tools document their dependencies in `requirements/optional.txt`.
For reusable sandbox tools, install Node.js and run
`npm ci --ignore-scripts --prefix runtime/learning-sandbox`. The sandbox runner
and its pinned dependency list are part of the source.

For a GitHub copy, keep local configuration, credentials, chat history, logs,
model weights, adapters, and virtual environments in their ignored locations.
Use the launcher scripts from source and install model assets on each machine.
GitHub can host the source and ZIP as a release. The app runs its Python
backend locally.

## Edit the app

| Source | What it controls |
| --- | --- |
| `beta/static/` | Classic desktop layout, Settings, chat, and player UI |
| `beta/` | Desktop app API, models, chats, attachments, and jobs |
| `helpers/` and `tools/` | Inference support, memory, and integrations |
| `scripts/beta_ui.py` | Browser and desktop startup |
| `scripts/V6Launcher.cs` | Windows executable launcher |

Project source is available under the [MIT License](LICENSE). Installed
dependencies, model weights, and optional runtimes have their own licenses.

## Optional integrations

- Voice uses the local packages listed in `requirements/optional.txt`.
- AI image generation uses the runtime described under **Settings → AI images**.
- To enable USB phone mirroring, install scrcpy and place its Windows release
  in `runtime/scrcpy/`. FFmpeg is needed for audio decoding and media conversion.
- Configure NAS connections in **Settings → NAS**. Supersonic can discover
  the current Windows account’s own installation when present. The release
  contains none of its configuration, saved queues, or sign-in data.

## API access

Every GET and POST requires `Authorization: Bearer <V6_API_TOKEN>`, including
health, model-list, and 3DS routes. OPTIONS provides no model or tool access.
The default bind address is `127.0.0.1`. Generate a secret and start the server:

```powershell
$env:V6_API_TOKEN = python -c "import secrets; print(secrets.token_urlsafe(32))"
python api_server.py 8000
```

Use that secret as your client's API key. Set `V6_API_HOST` explicitly to expose
the API on a LAN, and use a trusted network or TLS proxy: the built-in HTTP
server does not encrypt the token. Authenticated requests can execute host tools.
Browser CORS is disabled unless `V6_API_ORIGIN` names the allowed origin.
The legacy 3DS browser UI cannot supply this header without client changes;
do not bypass authentication to restore it.

## Execution and training boundaries

`tool_sandbox` bounds waiting in threads. It has no OS isolation and a timed-out
worker can continue producing side effects. `CodeSandbox` and `SandboxEvaluator`
run ordinary Python subprocesses. Their timeouts do not restrict files, network,
memory, or descendant processes. These two generated-code evaluators refuse
execution by default. Prefer an externally isolated disposable environment;
set `V6_ALLOW_HOST_CODE_EXECUTION=1` there, or explicitly accept host access.
This gate does not disable other agentic host tools. Idle corpus generation is
disabled initially and can be enabled via the existing `/idle on` command.
Generated assertions and rubric scores are dataset filters, not independent
proof of correctness or learning.

Self-training collects JSONL corpus and preference pairs. llama.cpp inference
does not provide an optimizer here. `SelfTrainingEngine(trainer=...)` accepts a
callable taking the parsed corpus, `rank`, and `alpha`, returning learned
GGUF-named NumPy A/B tensors. Without a trainer, synthesis fails explicitly and
preserves existing adapters. Export validates shape, finite values, and a nonzero
effective update, then replaces the export atomically. It never auto-activates.
This contract checks exported weights; it cannot prove the trainer learned them.

The ROME-named experiment uses pooled embeddings or synthetic hash vectors,
not calibrated per-layer activations. Export/editing requires
`V6_ALLOW_EXPERIMENTAL_WEIGHT_EDITS=1`. Algebra, export, loading, and fluency
are not evidence of improved recall or reasoning.

## Before/after evidence

Prepare independent JSONL cases with `id`, `group` (`recall`, `reasoning`, or
`locality`), `prompt`, and `expected`. Include all three groups. Use short exact
answers. Keep held-out tasks and their solutions out of training; the script
rejects direct prompt overlap, but cannot detect semantic leakage.

```powershell
python scripts/evaluate_adapter.py --model models/base.gguf --adapter adapters/candidate.gguf --suite tests/heldout.jsonl --corpus data/self_code_corpus.jsonl --output data/adapter-evaluation.json
```

This runs the same prompts with deterministic generation settings before and
after attaching the candidate, resets prompt state, and detaches it on exit.
The report retains outputs, group accuracy changes, regressions, suite/corpus/
adapter hashes, and settings. Exact match has limits: paraphrases may be correct
but fail. Review outputs and repeat across independent suites/seeds before making
broader improvement claims. No live model improvement has been established by
the unit tests.

## Maintenance and checks

For validation-gated persistent lessons and the separate real QLoRA training
workflow, see [Measured learning](docs/learning.md). Learned experience and
optimizer updates have separate evidence; daydream output does not certify either.

### Agent execution reliability

File tool turns now enforce a read/observation/action boundary in the CLI and
both API response modes. Independent adjacent reads can run together, but a
directory listing yields before further exploration, and dependent mutations
generated in that response are discarded. They are regenerated only after the
model sees actual evidence. Existing-file edits, moves, and deletes require a
source inspection first. History retains executed requests rather than invented
observations and unexecuted actions from the original response.

After each successful file mutation, the runtime uses the same tool runner to
read the result back. Writes/edits must match their submitted contents; moves
check destination contents and source absence; deletes require a specific
not-found result rather than treating any read failure as absence. JSON outputs
also receive a syntax check. Partial reads cannot verify a whole artifact.
These extra calls keep the caller's existing path restrictions and tool policy.

Unverified changes withhold completion for at most two recovery turns, within
the original turn budget, then return an explicit incomplete-task response.
CLI and API model prose is held until this check approves the response; TTS and
clipboard output also wait in the CLI. Internal-marker-only or token-truncated
responses do not count as completion. Exact whitespace in JSON argument strings
is preserved by file writes; use JSON tool arguments for trailing newlines.

This verifies persistence and JSON syntax, **not arbitrary task correctness**.
The model still must review the saved content against the user's request; sorting,
arithmetic, behavior tests, and other semantics need appropriate validators.
Directory moves and large/truncated read-backs require stronger verification and
may remain unverified. Non-file tools keep their existing execution contracts.
No extra shell commands or generated tests are run by this guard. API logging
escapes Unicode arguments so console encoding cannot abort a tool call.

Explicit data constraints now have a small trusted validator as well. It checks
ascending/descending order for JSON record arrays by a named key, named arrays,
or one unambiguous scalar array. For explicit mappings such as `net (sum of charge)`,
it independently reads the observed CSV source and computes the column sum with
decimal arithmetic, including paginated input. Failed checks keep completion
blocked and give V6 evidence to repair the saved file. No benchmark fixtures or
expected answers are available to these validators, and no generated code runs.
Ambiguous sorting scopes are skipped rather than guessed; explicit sums without
complete, unambiguous evidence remain unverified. The supported grammar is narrow
and does not cover arbitrary natural-language requirements or aggregation formulas.
Explicit sum-of-product mappings, such as `net (sum of units times cost)`, are
also supported. The form `each row/line as units times cost` plus an explicitly
named total field uses the same bounded decimal calculation.

CLI and API tool batches preserve action order across mutations. Only adjacent
read-only calls run concurrently, so `write -> read` observes the new contents.
Coding sessions keep their existing sequential edit/verify behavior. Unexpected
batch-runner exceptions become tool observations rather than discarding the batch.

Both API response modes now use the actual `LoopSafetyTracker`. Results are
tracked separately per call, including structured JSON failures, failed code
checks, timeouts, and arbitrary nonzero command exit codes. Payload case, types,
and whitespace remain significant when identifying duplicates. Repeating cycles
of up to four calls are detected. Legacy text tools still use heuristic error
classification; unstructured output is not a proof of success or failure.

API goal requests receive request-local planning instructions and use
`agentic.max_goal_steps` (default 30); ordinary requests use `agentic.max_steps`
(default 8), matching CLI limits. Internal callers can pass an explicit limit.
Reaching an API step limit reports possible incomplete work. A streamed stop
message remains visible even after earlier progress text. Planning instructions
do not independently verify task completion or provide durable task resumption.

`run_command` honors `cwd` (default V6 root) and `timeout` (1–600 seconds,
default 60). The string `elevated: false` does not request administrator access.
Command timeouts do not guarantee descendant-process termination.

Run the deterministic runtime regressions without loading models or live tools:

```powershell
python -m unittest discover -s tests -p test_agentic_reliability.py -v
python -m unittest discover -s tests -p test_action_observation.py -v
python -m unittest discover -s tests -p test_artifact_constraints.py -v
```

For a real-model evaluation of 20 file/data automation tasks:

```powershell
python -m unittest discover -s tests -p test_agentic_eval_sandbox.py -v
python -u scripts/evaluate_agentic_tasks.py --run
```

Without `--run`, the script lists the tasks without loading a model. A live run
starts and closes its own MTP server on a dedicated loopback port, using the
configured model, context, and performance settings. It requires available GPU
memory and refuses to silently substitute a different inference runtime. It uses
the maintained nonstream API loop with a dedicated tool prompt, rather than
loading the normal API's personal memory and host-tool initialization.

Each task receives a fresh synthetic workspace and conversation. Only bounded
file reads/writes, exact edits, individual-file moves/deletes, and directory
listings are exposed. Paths cannot leave the workspace; no shell, network,
desktop tools, or generated-code execution is exposed to the model. This is a
capability sandbox, **not OS isolation**. Independent artifact checks, including
preservation of unrelated inputs, determine pass/fail; final-answer claims do
not earn credit. The default budget is 12 model turns and 640 output tokens per
turn. The 180-second task deadline is checked between calls; an in-flight model
request has its own timeout and may exceed that deadline.

Results are checkpointed under `logs/agentic-eval/<UTC run timestamp>/` as
`report.json`, `report.md`, individual task transcripts, and retained workspaces.
This suite does not measure unrestricted agent behavior or prove general model
improvement. It does not change model weights, adapters, or personal config.

### Quick commands, retrieval, and displays

Local spoken replies and microphone input use Kokoro and Whisper on CPU.
See [Local voice](docs/local-voice.md) for `/tts`, `/mic`, `/listen`, and the
offline round-trip check. Assets must be cached before offline use.

Clear music commands use the existing tool executor directly, without model
generation: `play some music for meh plz`, `pause music`, `resume music`, and
`play my favorites`. Bare `pause`, `skip`, `next`, or `resume` use this route only
when recent conversation indicates music. Compound/ambiguous requests keep the
normal model path. Simple `mute`, `unmute`, `volume up/down`, and `set volume to
45%` also bypass generation. Replies use real tool results, including failures;
the CLI reports command duration rather than a fabricated tokens/second value.
The API supports these shortcuts for streamed and ordinary responses as well.
Playback/file scanning/network delays inside the tools can still affect latency.
`play sum music` is also recognized; `play again` resumes when recent conversation
indicates music. The CLI times from the return of submitted input (or completed
voice transcription), through tool dispatch and player command launch, to tool
completion. Typing, speech recognition, audible sound onset and TTS are not
included. Player launch timing marks starting the native CLI process; it does
not claim to measure when the app or audio device actually processes the command.

Music now opens the Supersonic desktop app and uses its native command interface.
There is no pygame/terminal audio fallback. Generic music and favorites requests
sync all starred songs into a private, V6-managed `V6 Favorites` playlist and load
that entire playlist into Supersonic with shuffle. These are the same songs as
the Favorites Songs tab; the command does not navigate that tab. Supersonic owns
the queue and advances at the end of each song. `resume` / `play again` continue
the existing queue. Specific song searches still start one matching track.
Only the V6-marked playlist owned by the configured user is updated; existing
personal playlists and starred flags are kept. Empty/unavailable favorites fail
without replacing the current queue. Playlist synchronization uses the
[OpenSubsonic playlist API](https://opensubsonic.netlify.app/docs/endpoints/createplaylist/).
Pause, resume, stop, and skip target
Supersonic directly. Set `V6_SUPERSONIC_EXE` if it is installed outside the usual
Program Files or per-user Programs locations. Restart V6 to apply the change.

Compacted conversations can retrieve eight archived source excerpts with a
1,536-token retrieval allowance (formerly four sources/768 tokens). The global
16K context and final token-budget checks still apply. Archive retrieval remains
scoped to its conversation; it does not automatically search unrelated chats.

For screen inspection, ask Gemma to use `control_desktop`, `action: inspect_screen`,
`target: all monitors`, or `target: monitor 2`. The optional `monitor` argument
also accepts a monitor number. Monitor 1 is the primary display; other displays
can also be selected with `left monitor`, `right monitor`, `smaller monitor`, or
`larger monitor`. Position uses desktop layout; size uses pixel area, not physical
panel inches. Ties ask for a monitor number rather than guessing. Displays
are numbered by desktop position, which may differ from Windows Settings labels.
Images are captured separately at native resolution, with monitor bounds and
labels, and all attachments reach the CLI/API vision pipeline. DPI scaling and
negative desktop coordinates are supported. Display geometry can appear in
ambient context, but pixels are captured only when the inspection tool runs.
More images consume vision context and take longer to process; inspect a single
display when possible. This change adds viewing, not automatic multi-display
mouse-coordinate translation. Restart the app to load the updated code.

### Prompt cache settings

This installation uses a 2,048 MiB saved-prompt cache and eight context
checkpoints. The larger comparison profile uses 8,192 MiB and 32. The benchmark
keeps the model, 16,384-token context, FP16 KV cache, three MTP draft tokens and
projector the same. The cache stores reusable computation. Its configured limit
covers saved prompts, while the process also holds model and inference state.

On the RTX 5060 Ti, both profiles passed all eight streaming smoke cases
recorded in `logs/memory-cache-workload-v2.json`. The active profile used about
1.9 GiB less peak process RSS (9.93 versus 11.79 GiB) with the same sampled
device-wide VRAM peak. Time to first text on the 11,541-token prompt was about
6.5 seconds in both profiles. Its warm follow-up took about 0.30 seconds in
both. Keep the 2,048 MiB and eight-checkpoint configuration for this workload.
The comparison ran each profile once and its timings depend on prompt mix,
cache reuse and background GPU usage.

Validate launch arguments without loading a model:

```powershell
python scripts/benchmark_memory.py --check-only
```

For a sequential live comparison on a free GPU:

```powershell
python scripts/benchmark_memory.py --output logs/memory-cache-workload.json
```

The report includes launch time, time to first text, total turn time, peak
process RAM and sampled device-wide VRAM. The workload includes a cold first
reply, long chat and follow-up, chat switch and return, and image input.
The benchmark starts and stops only its own model servers.

```powershell
python -m unittest discover -s tests -p test_training_security.py -v
```

Some older `test_*.py` files are live scripts with model loading and host side
effects at import; do not run unrestricted discovery on the entire folder.
Keep runtime data, models, adapters, backups, and generated projects separate
from maintained source. `.gitignore` excludes runtime output and local config;
it does not delete existing files or untrack previously committed files.
Older backups are in archive/backups; optional demos and 3DS tools are in extras/.
Generated projects and Mini model paths remain in place for compatibility.
See docs/folder-layout.md for what is needed and what is optional.

In V6 Beta, Settings → NAS accepts your own dashboard, Sonarr and Radarr URLs.
Sonarr and Radarr can be configured independently. Storage and local weather
require a dashboard with the compatible widget API. URLs and mount paths are
saved under the ignored `data/beta/` folder; Arr credentials are stored separately
with Windows DPAPI. Disconnect a service key before changing its URL.
Navidrome playback uses the local Supersonic configuration and credentials.
Hubspace uses `HUBSPACE_USERNAME` and `HUBSPACE_PASSWORD` from the environment or
the ignored local `.env`. Review staged files before publishing V6.

Settings → Voice & files selects Kokoro or an installed Windows Speech voice
for spoken replies. The Kokoro preview exporter remains available separately.
Agent tools lists known pip packages per tool and can install missing packages
into the managed V6 Python environment when you click Install.

The large CLI and older broad exception handlers still need incremental
extraction; new policy and evaluation logic lives in small shared modules.
