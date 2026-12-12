# Workspace tools

The beta workspace adds six connected features:

1. **Task progress.** Expand the status beneath a reply to inspect actual tool starts, results, recovery events, and completion checks. Saved chats retain the trace after reload. These events do not contain private model reasoning or raw tool arguments. “Reply finished” means generation ended; verification is identified separately.
2. **Desktop recovery.** After a known failed desktop action, V6 requests fresh UI inspection. When inspection exposes the exact target, it can use that observed UI element instead of repeating a stale visual click. Recovery is bounded. Timeout, busy, and unknown-outcome actions are not automatically repeated.
3. **Stop task.** Cancellation prevents subsequent actions and signals newly started transfers, transcodes, and media downloads owned by the task. The trace shows Stopping until those jobs report a terminal state. A transfer stops between copy or verification chunks and removes its current partial file. Finished files from a batch are kept. The download button in Now playing becomes Stop while a job is active. Download cancellation checks progress and processing boundaries, so an in-flight network read or media conversion can take time to return. The task trace identifies dispatched desktop inputs and records post-click inspection when available.
4. **Personal memory.** The sidebar opens searchable categories with edit, remove, and Undo. Revision checks and a shared process lock protect concurrent writers. This covers personal facts, preferences, rules, and conversation summaries. Ranked memories must meet a relevance threshold before they enter chat context. Explicit memory search still shows broader matches. Chat history, knowledge graph records, and learned coding experiences use their own retrieval. Undo retains the original item locally.
5. **Model profiles.** Assign installed models to Quick chat, Coding, and Images & media in Settings. Use applies the selected model through the existing model lifecycle. Images & media requires a media-capable model. Applying a profile does not tune or train a model; switching releases the current model and the next request loads the selected one.
6. **Commands.** Press Ctrl+Shift+P or use Commands in the sidebar. Search fixed workspace actions, profiles, and saved chats. Arrow keys select, Enter runs, and Escape closes the palette.

The compact Now playing display remains available for existing system media sessions. Temporary chats retain their tools/memory isolation.

## Validation

On November 7, 2026, 170 targeted tests passed, including authenticated task cancellation, sandbox worker accounting, desktop recovery contracts, optimistic memory edits and Undo, concurrent process locking, model profiles, streaming, temporary chats, and existing media behavior. Python compilation and frontend JavaScript syntax checks also passed.

An isolated browser fixture verified task events over HTTP/SSE, Working → Stopping → Task stopped while an action finished, reload persistence, memory edit/remove with Undo, profile assignment/application, command keyboard navigation, and a 390px command/memory layout. Fixture memory was separate from personal data. Native V6 was launched and the command palette and updated sidebar were observed.

These checks do not establish universal desktop recovery, general intelligence, or semantic correctness for every completion. Completion checks report the evidence available to the runtime.
