# V6 folder layout

Open **Start V6 Beta.bat** for the desktop app. `config.json` contains personal
settings and secrets; keep it private. The terminal and standalone API entry
points remain at the root so existing launchers keep working.

| Location | Purpose | Needed for desktop V6? |
| --- | --- | --- |
| `beta/` | Desktop UI and local service | Yes |
| `helpers/`, `tools/`, `scripts/` | Shared runtime, native tools, launch utilities | Yes |
| `models/` | Main GGUF model and projectors | Yes, for models you use |
| `runtime/` | Learning sandbox source and optional local runtimes | Yes for the corresponding features |
| `data/beta/` | Saved chats, attachments, preferences and learning state | Keep |
| `data/weight-training/` | Downloaded training models and training work | Optional for everyday chat; keep to resume training |
| `adapters/` | Learned/training adapter artifacts | Keep if used by your models |
| `logs/` | Runtime logs, evaluation reports, screenshots | Not required for inference; useful for diagnosis |
| `generated_projects/`, `temp/` | Generated projects and experiment work | Optional |
| `requirements/` | Beta, optional, terminal and training dependency lists | Setup only |
| `.venv-training/` | Separate Python training environment | Training only |
| `tests/`, `docs/` | Regression checks and documentation | Development/reference |
| `.code_history/`, `__pycache__/` | Local rollback history and Python caches | History useful; caches regenerate |

Install your own optional runtimes under `runtime/`. For USB phone mirroring,
place the Windows scrcpy distribution in `runtime/scrcpy/`.

## Phone media

- **Play on this PC** starts the exact same-account Navidrome song in Supersonic,
  loads its album queue at that exact track when Shuffle is off, then seeks near
  the freshly reported phone position. With Shuffle on, V6 preserves the exact
  song and its Next/Previous controls continue through that song’s album when
  Supersonic has only a single queued song. Existing multi-song queues are kept. After PC playback is verified, V6 pauses the same song on
  the USB-connected phone and checks the result. Without USB, PC playback still
  starts but V6 reports that phone pause could not be verified. This is not
  synchronized audio. A missing position is reported as a partial
  result. Changed/ambiguous songs are rejected instead of guessed.
- **Mirror phone** appears in the expanded media menu only for an authorized USB
  device. It runs bundled scrcpy in a separate **V6 · Phone** window without
  forwarding audio. Unplugging closes scrcpy naturally; another click reopens it.
  The square icon switches to **Stop mirroring** while active and closes only V6’s
  own scrcpy process. Both device buttons have their own subtle animations, with
  reduced-motion support. Closing V6 also closes its mirror. Errors are recorded in `logs/phone-mirror/scrcpy.log`.
- The AI has the same actions through `media_menu`: `play_on_pc` with observed
  `expected_title`/`expected_artist`, and `phone_mirror` with `mirror_action`.
