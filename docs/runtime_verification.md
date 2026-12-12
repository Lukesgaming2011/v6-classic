# Runtime response, arithmetic and browser verification

The shared `ActionObservationGuard` now checks explicit final JSON contracts in
the nonstream API, streamed API and CLI. Normal conversation is unchanged.

- A requested JSON number, string, boolean, array or object is checked before
  release. Complete markdown fences and unambiguous single-field scalar wrappers
  can be normalized. Multiple fields are not guessed. Decimal precision is
  preserved; duplicate keys and non-finite numbers are rejected.
- Failed final answers get bounded retries. Retried JSON answers use the local
  backend's schema-constrained decoding. Streaming holds these proposed answers
  until validation, so a rejected answer is not emitted first.
- Explicit numeric expressions use bounded Decimal arithmetic. Explicit,
  unambiguous minute durations plus 24-hour starts have a clock check. Unsupported
  word problems are not silently translated into expected answers.
- When `calculate` is available, recognized numeric calculation requests require
  a successful calculator observation and a matching final number. The model
  still has to choose the right expression and units. Calculator evidence alone
  cannot prove that a word problem was interpreted correctly.
  A numeric retry can constrain the final value to the observed calculator result
  when it can be represented by the backend schema without loss of precision.
- Explicit grouped CSV product totals are checked against complete observed
  source data, including keys and exact decimal totals. Ambiguous/missing sources
  cannot certify success. Other natural-language aggregation requirements may
  remain unsupported.
- Missing tool names and internal channel markers trigger recovery rather than
  completion. Retry decoding can constrain a complete tool/arguments envelope;
  the parser accepts only complete JSON for this envelope path. Browser form text
  keeps values such as `003`, `true` and `50%` as text. Browser calls execute one
  at a time so later actions can use actual observations.

`tools/calculate.py` has no shell, network, filesystem access, imports from model
code, or Python eval. It accepts bounded numeric `+`, `-`, `*`, `/` expressions
and parentheses; inexact division and unsupported operations return errors.
It becomes available through normal tool discovery on the next V6 start.

This does not implement arbitrary JSON Schema inferred from prose or a general
semantic proof of every answer. Retry schema support was checked against the
installed MTP backend; incompatible backends should surface their request error.

Run the focused regressions with:

```powershell
python -m unittest discover -s tests -p test_response_reliability.py
```

Run the broader real-model test with the guarded runtime and pure calculator:

```powershell
python scripts/evaluate_capabilities.py --run --guarded-reasoning --calculator
```

Expected values and task fixtures are unchanged from the baseline evaluation.
The calculator is an additional permitted capability, so before/after scores
describe the system change rather than an improvement to the model's weights.

Original files are retained in `archive/backups/output-arithmetic-browser-20261017`.

Structured reasoning also has a pure `reasoning_check` tool. It interprets a
small allowlist of expression syntax over supplied JSON, including Boolean
logic, indexing, filtering, string mappings and explicit state updates. State
updates return an actual trace and can stop after a supplied terminal condition.
There is no Python eval/exec, import, attribute access, host I/O or persistent
memory. Budgets cap AST size, operation count, intermediate size and steps.
This is a bounded interpreter, not an OS sandbox for arbitrary generated code.
Decimal arithmetic should still use `calculate`; division in reasoning_check
uses Python floating point. The model must translate the source rules correctly:
executing a wrong expression cannot establish semantic correctness.

## Typed sequence and event operations

Advanced model-facing typed guidance and schema-constrained transport are
**experimental and off by default**. Set `$env:V6_TYPED_REASONING='1'` before
starting V6 to opt in. Default prompts and expression-tool descriptions retain
their prior versions. Explicit typed requests to the pure tool remain supported.
The advanced mode reduced runtime errors but did not improve answer accuracy in
the frozen comparison; it must not be described as an intelligence improvement.

`reasoning_check` also accepts bounded JSON operations without expression syntax:

```json
{"action":"sequence","state":[2,5],"operations":{"copy":{"op":"duplicate"},"raise":{"op":"increment","amount":4}},"program":["copy","raise"]}
```

This returns result `[2,5,9]` and trace `[[2,5],[2,5,5],[2,5,9]]`.
Alternatively provide `steps`, an array of operation objects. Do not combine
steps with operations/program. Available operations include duplicate, swap,
increment, add_top, pop, push, reverse, rotate_left, simultaneous character
substitute, and token-boundary-preserving decode. Decode maps encoded tokens
back through a one-to-one original-symbol-to-token codebook.

Event machines use action `transition`, a string initial `state`, `events`, a
`transitions` object mapping state/event to next state, and `terminal` states.
An optional `max_steps` limits consumed events; `on_limit` specifies the fallback
state if that limit is reached outside a terminal state. A terminal state stops
before consuming further events, including an initially terminal state.

All paths allow at most 40 operations/events and 16000-character state/trace
representations. Unknown operations, unmapped tokens, stack underflow, ambiguous
codebooks, unexpected fields and unsupported input types fail explicitly.
No model-authored code is evaluated by the typed interface. Arrays/strings in
final answers must agree with the last observed typed sequence result; semantic
correctness still requires translating the user's original rules correctly.

Run `python -m unittest discover -s tests -p test_typed_reasoning.py`.

In experimental mode, explicit final JSON requests use a constrained transport
envelope: either `{"tool":"name","arguments":{...}}` or `{"final":value}`.
The runtime unwraps final values before display and never interprets tool-shaped
data inside a final envelope as an action. The schema constrains names, fields,
operation parameters, and JSON types from the first call. Repair turns retain
both tool and final branches, allowing source interpretation errors to be fixed.
Reasoning state strings such as `"true"`, `"yes"`, and `"50%"` preserve their
literal types rather than being converted to flags or percentages.
Run the regressions in `tests/test_tool_protocol.py`.

## Client system policies and tool catalogs

In agent mode both API response paths attach the actual tool catalog even when
the client supplies a system message (including the beta UI). Client policies
are preserved; only V6's marked tool-context block is refreshed. Memory context
is not removed. Self-contained questions receive a compact catalog with real
tool names and parameter names; external/coding actions receive full contracts.
This avoids forcing long examples into every small reasoning request.
Conversation-only and temporary chats retain their separate
tool-free paths. Run the regressions in `tests/test_agentic_catalog.py`.

New tools are discovered on the next normal V6 start. Tests:
`python -m unittest discover -s tests -p test_bounded_reasoning.py`.
