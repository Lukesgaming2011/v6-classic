# Continuous sandbox learning

The former 384-output-token, 64-request, ten-minute and daily-cycle limits are
removed. Successful idle sessions have no fixed cooldown. Old daily_cycles
settings are ignored. A failed session waits 30 seconds before retrying, and
normal user activity still requires the configured idle delay. Generation omits
max_tokens and has no training read-time deadline. The model's context window
still physically applies: a length-finished stream is retried as a fresh concise
result, rather than accepted as complete. Stop and foreground chat preempt work.

Each session practices one skill with synthetic cases and sandbox tools.
The review-round setting controls how many times it may revise a training
answer. Continuous idle work requires Idle learning enabled. Start practice now
performs one supervised session without changing that setting.

## Explicit capabilities

- run_code executes JavaScript inside a fresh QuickJS WebAssembly VM in a separate
  worker. The submitted code is never evaluated by Node or Python. There are no
  Node, shell, host-file, desktop, credential or direct network bindings. Stop
  terminates the owned worker, including infinite loops. Python and arbitrary OS
  commands are not supported by this JavaScript sandbox.
- write_file, read_file and list_files access only
  data/beta/idle-learning/sandbox. Absolute paths, traversal, alternate data
  streams, device names and resolved paths outside this workspace are rejected.
- calculate and reasoning_check expose the existing pure reasoning tools.
- web_search and fetch_url provide public internet research. Requests are GET
  only, credential-free, without browser accounts, cookies or saved sessions.
  Public HTTP(S) addresses on standard ports are checked, and the connection is
  pinned to the checked IP. Redirects are checked again. TLS verification stays
  enabled. Private/local/reserved/multicast and metadata endpoints are rejected.
  Only text responses are read; fetched installers are not executed.

No fixed training budget does not mean infinite physical resources. VM memory is
contained to 512 MiB per code worker; output, network response and observation
sizes are bounded. These containment/transport limits do not count sessions,
model requests or elapsed learning time. Network connections retain transport
timeouts so unreachable sites return tool errors rather than hanging a session.

Tool results appear in the live activity log. Web content provides reference
data. The model practices on two examples and drafts a self-contained revision
of the latest verified lesson for the skill. A candidate faces that lesson
on six fresh paired cases with the same model, review policy, and tools.
Promotion requires three paired wins, zero regressions or errors, and passing
the selected earlier cases the verified method already handled. Earlier failures
can inform the draft and remain outside the six fresh pairs.

When the baseline gets at least four of six right, the scheduler rotates through
other skills for the next three completed cycles before reconsidering that skill.
Skill transfer and codebase practice can be preferred when enabled. Each
promotion records the parent lesson. Only the newest verified revision for a
skill is retrieved, and Undo falls back to the previous revision. These checks
measure behavior on small synthetic suites. Practice saves guidance for future
requests and leaves model weights and personal chats untouched.

## Setup and validation

The runtime and pinned lockfile live in runtime/learning-sandbox. Restore its
dependencies with npm ci --ignore-scripts in that directory; Node must be on PATH.
The normal Python environment is unchanged.

Tests run real WASM code, reject host escapes and path traversal, stop infinite
code, check public web and redirect restrictions, and test request counts beyond
the former limit. A public MDN page and search returning the QuickJS repository
were read successfully. Synthetic model fixtures test tool sequencing, context
recovery, validation, rollback and the live UI. These checks do not establish a
new intelligence score or live-model improvement.

Runtime reference: [QuickJS Emscripten](https://github.com/justjake/quickjs-emscripten).
