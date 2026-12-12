# Conversation context

Settings includes a per-model Conversation context slider labelled Remembers
least → Remembers most. This controls the amount of conversation available to
one inference request, including instructions, tool results, media tokens, and
the reply budget. It does not train the model or change personal memory storage.

V6's practical minimum is 4,096 tokens. The maximum is read from the selected
GGUF's training-context metadata: the installed Gemma 4 12B reports 262,144 and
Mini E2B reports 131,072. A model without readable context metadata receives a
clearly labelled conservative 16,384 cap. Values outside the advertised range
are rejected by the server. Standard presets and existing custom values are
available on the slider, with a Recommended button/tick.

The recommendation prefers a context up to 16,384 that fits a conservative GPU
budget. Both installed models currently recommend 16,384. Saved settings are
per model in `data/beta/models.json`, independent of private root configuration.
Saving a different context for the active model releases its owned inference
process; the next message reloads it with the new allocation. A busy reply or
still-finishing tool action blocks the change. Changing a preference for an
inactive model does not switch models.

The chosen value reaches both the MTP server and original llama.cpp fallback
through `V6_API_CONTEXT_TOKENS`. Standalone API launches retain their previous
configuration unless this override is supplied. Externally managed engines
cannot change context from the beta UI.

VRAM is an estimate, not a measured allocation or a guarantee that loading will
succeed. It includes model file size, the default model's configured MTP draft
and media projector, F16 key/value cache dimensions per attention layer, the draft model’s own F16 cache, and a
2 GiB runtime allowance. Sliding-window layers reserve their window plus a
microbatch unless
full SWA allocation is configured. Shared caches, batch buffers, media input,
driver overhead, other applications, and GPU placement can change actual usage.
NVIDIA total VRAM is shown when available, along with a working budget reserving
at least 2 GiB or 15% for headroom. Estimates above that budget are highlighted.
Contexts above 32K explicitly say they have not been tested on this GPU. The
model maximum remains selectable; it is an architecture limit, not a fit guarantee. Unknown cache metadata yields an unavailable estimate rather than
an invented number.

Validation: 91 targeted tests passed across context settings, download folders,
models, MTP commands, task/memory tools, media isolation, temporary chats, and
streaming. Fixture tests verify GGUF bounds, increasing KV estimates, per-model
persistence, API authentication/validation, context reload behavior, and the
owned child-process environment. Browser checks verified both installed model
limits, slider minimum/maximum, Recommended, and default download persistence.
No high-context GPU load benchmark was run.
