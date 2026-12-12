# Model setup and personalization

Settings → Models configures each local GGUF independently. Register a language
model, select it, then choose optional files under Inputs & acceleration.
Qwen, DeepSeek, Gemma, Llama and other llama.cpp-compatible architectures use
their embedded chat templates through the installed native runtime. A family
name alone does not establish that a particular checkpoint is supported.

- **Projector:** use the mmproj released for the exact model. Known embedding
  size mismatches are disabled in the list and rejected on save. Matching sizes
  are necessary but do not prove compatibility; the native loader checks further.
- **Audio:** enable only with an audio-capable model and projector. Vision-only
  setups accept images and sampled video, and reject audio attachments.
- **Acceleration:** Off uses ordinary decoding. Speculative draft uses a
  compatible smaller language model. MTP uses compatible external prediction
  heads, or built-in heads when GGUF metadata identifies them. These are separate
  modes; selecting arbitrary GGUFs cannot add MTP to an unsupported model.
- **Model thinking:** Automatic follows the model template. On/Off requests are
  honored only by models that support thinking controls. Existing Gemma setups
  default to direct answers, preserving their previous runtime behavior.
- **Context & VRAM:** retains per-model context settings, the model maximum,
  a recommended value, estimated working budget and risk labels. Selected
  projector/draft weights and caches contribute to estimates. Unknown compressed
  cache layouts or unknown draft costs produce an unconfirmed estimate, rather
  than a fit claim. These are estimates, not GPU measurements or quality scores.

Saving changed setup releases the selected owned engine; the next message loads
the new configuration. Active replies and tool actions block setup changes.
Other models' settings and active non-V6 processes are preserved. Native loading
errors do not silently substitute Gemma's chat or vision handler for another model.
Generic multimodal preflight obtains actual prompt-token usage from a one-token
local native request; its output is discarded before the normal answer request.

Projector/draft files can be registered by local path, including outside V6.
No model weights, projectors or drafts are downloaded automatically. Missing or
incompatible files must be replaced with the correct checkpoint's files.

Settings → Appearance offers Sage, Blue, Violet, Rose, Amber, Teal and Silver
accents independently of Light/Dark/Black. Both choices persist locally.
Dialog, panel, message and button motion respects reduced-motion preferences.

Validation: mocked Qwen/DeepSeek GGUF profiles, file/metadata checks, native
command construction, API authentication, busy setup guards and persistence;
live installed Gemma Mini text inference and Gemma 12B vision through the generic
backend. Other model families require their own compatible GGUFs for live tests.
