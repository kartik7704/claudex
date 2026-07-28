# claudex

Dispatch real implementation work to Codex programmatically from Claude Code, instead of relaying prompts through the desktop GUI by hand. Wraps `codex exec` with a clean JSON in/out contract and a session registry so a dispatch can be resumed later by name.

Script: `claudex.py` (this repo — clone it and point the command below at wherever you put it). Registry: `~/.codex/claudex_sessions.json` (plain JSON, read/write it directly).

---

## When to use this vs. your own tools

Use claudex when the work is **real implementation in a separate codebase or sandbox** that specifically benefits from routing to Codex — parallelizable bulk work worth offloading outside your own context (bulk refactors, large mechanical transformations, work you specifically want on a different model).

Don't reach for it as a default. If the work is research, an in-repo edit, or something you can just do yourself with your own tools, do that instead — claudex exists to remove the *clipboard-relay* tax of manually copying prompts into a separate app, not to offload work that doesn't need offloading.

## Dispatch

```bash
echo '{"prompt": "...", "cwd": "/abs/path/to/workdir", "sandbox": "workspace-write", "name": "my-label"}' | python3 /path/to/claudex.py
```

Request fields: `prompt` (required), `cwd` (required unless `resume` is set), `sandbox` (`read-only` | `workspace-write` | `danger-full-access`, default `workspace-write`), `model`, `reasoning_effort` (`none|minimal|low|high|xhigh|max`), `timeout` (default 120s), `name` (label this dispatch for later resume).

Response: `{"ok": true, "message": "...", "tokens": N, "session_id": "019f...", "registered_as": "my-label"}` or `{"ok": false, "error": "..."}`.

`session_id` is read back from the actual session file codex wrote after the run — ground truth, not derived from the invocation — so trust it over anything else.

**Always pass `name`** when the work might need follow-up later (multi-step builds, anything you might want to check back in on). Skip it for one-shot fire-and-forget asks.

## Resume

```bash
echo '{"prompt": "...", "resume": "my-label"}' | python3 /path/to/claudex.py
```

`resume` takes either a registered `name` or a raw session UUID. Inherited automatically from the original session: **cwd, sandbox** (codex's `exec resume` has no `-C`/`-s` flags — don't try to pass them, they're silently ignored by claudex.py on the resume path). **Not inherited:** `model` — codex does not auto-pin the original model on resume, it warns and falls back to its own default. If the follow-up needs the same model, pass it explicitly (check the registry entry for what was used).

## Reading the registry

`~/.codex/claudex_sessions.json` is just JSON — read it directly to look up a session_id by name, see what a session was last doing (`last_prompt`), or check its `model`/`cwd`. No dedicated tool for this, it's a plain file.

```json
{
  "my-label": {
    "session_id": "019f...", "cwd": "/abs/path", "model": "o3",
    "created_at": "...", "updated_at": "...", "last_prompt": "first 200 chars..."
  }
}
```

A resume call only updates the registry if it *also* passes `name` — a bare resume (no `name`) reads the registry but doesn't write back to it.

## Known limits

- **CLI sessions and the Codex desktop GUI app do not share session state.** Only sessions dispatched through `claudex.py` (or the CLI directly) are resumable this way. A session run in the GUI is invisible here.
- **Same-cwd parallel dispatches can race.** The session-file lookup guards against cross-cwd misattribution (verifies the found session's cwd matches the request) but two concurrent named dispatches to the *same* cwd can still pick up each other's session file. Don't parallelize named dispatches sharing a cwd.
- **No `codex review` (PR-review mode) support** — only `codex exec` is wrapped.
- `codex resume`'s interactive TUI picker needs a real TTY and cannot be driven from an agent's shell tool — irrelevant here since `claudex.py` always uses the non-interactive `codex exec resume` path.

## Failure handling

- `{"ok": false, "error": "bad JSON on stdin: ..."}` — the request JSON itself was malformed, fix and retry.
- `{"ok": false, "error": "codex exec timed out after Ns"}` — raise `timeout` in the request if the task is genuinely long-running, don't just retry blind.
- `{"ok": false, "error": "codex exec exited N", "stderr": "..."}` — read the `stderr` tail, it's the actual codex error (auth, sandbox denial, bad model name, etc.).
- If `session_id` comes back `null` on an otherwise-`ok: true` response, the session file lookup failed to find/verify a match — the dispatch itself still ran fine, but it isn't resumable by name.

## Setup

1. `codex login` (works with a ChatGPT login, no separate API key needed).
2. Clone this repo, note the path to `claudex.py`.
3. In your Claude Code skills directory (or equivalent for your agent), add a skill file pointing at this script — copy this file as a starting point and adjust the path in the examples above.
