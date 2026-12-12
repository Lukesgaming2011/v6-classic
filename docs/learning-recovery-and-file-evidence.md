# Learning recovery and file evidence

The November 8 Hello chat (created 23:16 Pacific) claimed a night image was
created and moved. Its creation turn ran only system_monitor; subsequent turns
often ran no tools, or an unsupported file_management search followed by a folder
listing. Neither claimed image path was present when checked. The original chat
and historic task records are retained unchanged.

The learning reports include one context-length event followed by an empty or
incomplete response error, and many invalid-JSON checks. They do not establish a
JavaScript worker crash: the inspected runs contain no executed sandbox-code call.

The API's ordinary conversation stream hides tool blocks. Learning had used that
same stream while expecting to receive tool requests. Dedicated v6_learning
requests now force ephemeral conversation-only inference, strip thought channels
but preserve tool protocol blocks for the sandbox controller. Ordinary chats keep
the original redaction behavior. Nothing on this path executes host tools.

The learning controller accepts complete JSON fences and standard/native tool
blocks, repairs non-JSON task answers and retries incomplete streams. Both output
length termination and HTTP/SSE context errors trigger context recovery. It keeps
the original task and recent actual observations, backed by a per-session checkpoint.
Growing tool transcripts compact before overflowing. Code and results persist in
the sandbox's .runs directory; run_code can rerun a workspace-relative saved script.
These mechanisms preserve work within a running session. They do not promise that
an arbitrary interrupted learning session resumes automatically after app restart.

File completion checks now reject creation/move/edit claims without an observed
mutation, and check exact unobserved claimed paths through file_management stat.
A listing of another directory is not proof that a particular output exists. Stat
supports binary file existence/type/size; it does not prove that an image has the
requested visual quality. The unsupported search action now delegates to file_search.
Response-check labels no longer imply independent verification of every factual claim.

Newest/latest/current product questions now trigger the existing real web-lookup
path. This fixes the missing lookup on the Hello Samsung question, without claiming
that model factual accuracy is perfect.

Tests reproduce hidden tool blocks, interrupted/context-limited streams, checkpoint
preservation, saved-code reruns, fenced JSON, false file claims, exact missing paths,
binary stat and current-product lookup detection. These are targeted regression
checks; live-model reliability and broad intelligence remain separate measurements.
