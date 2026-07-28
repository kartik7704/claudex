# claudex

A stdin/stdout interface for dispatching jobs to [Codex CLI](https://github.com/openai/codex)
— callable from Claude Code the same way it dispatches a subagent via the Agent tool.

## Why

Claude Code already has shell access, so it can call `codex exec` directly — no MCP
server needed (confirmed against `hampsterx/codex-mcp-bridge`'s own README, which says
as much for any client with shell access). What's missing without a wrapper is:

- the read-only sandbox default blocking file writes (needs `-s workspace-write`)
- token usage and the full transcript print to **stderr**, not stdout — only the final
  agent message is on stdout
- ANSI color codes in the output need stripping before anything can parse it

`claudex.py` handles all three, so the caller gets a clean JSON in/out contract instead
of hand-assembling flags and regexing terminal output each time.

## Usage

```bash
echo '{"prompt": "...", "cwd": "/abs/path/to/workdir"}' | python3 claudex.py

# resume a prior session by the name it was dispatched with
echo '{"prompt": "...", "resume": "my-session-name"}' | python3 claudex.py
```

### Request (stdin, JSON)

| field              | required | default            | notes                                              |
|--------------------|----------|--------------------|-----------------------------------------------------|
| `prompt`           | yes      | —                  | instructions for Codex                             |
| `cwd`               | yes*     | —                  | working root; passed as `-C`, becomes writable. *not required when `resume` is set — resume inherits the original session's cwd |
| `sandbox`           | no       | `workspace-write`  | `read-only` \| `workspace-write` \| `danger-full-access`. Ignored on resume — codex has no `-s` flag for `exec resume`, it inherits the original sandbox |
| `model`             | no       | codex's own default| overrides `-m`. On resume this is an explicit pin — codex does NOT auto-pin the original model, it warns and falls back to its own default if omitted |
| `reasoning_effort`  | no       | codex's own default| `none\|minimal\|low\|high\|xhigh\|max`             |
| `timeout`           | no       | `120`              | seconds                                             |
| `resume`            | no       | —                  | a name previously passed as `name` on a dispatch, or a raw session UUID. Runs `codex exec resume` instead of a fresh `codex exec` |
| `name`              | no       | —                  | label this dispatch for later resume. Recorded in the session registry after the run completes |

### Response (stdout, JSON)

```json
{"ok": true, "message": "<codex's final agent message>", "tokens": 2141, "raw_tail": "...", "session_id": "019f...", "registered_as": "my-session-name"}
```

`session_id` is read back from the actual session file codex wrote after the run (ground
truth), not derived from the invocation. `registered_as` is the `name` if one was given
and the session file was found, otherwise `null`.

On failure: `{"ok": false, "error": "..."}` (with `stderr` tail included when it's a
nonzero exit).

## Session registry

Any dispatch given a `name` is recorded in `~/.codex/claudex_sessions.json`:

```json
{
  "my-session-name": {
    "session_id": "019f...",
    "cwd": "/abs/path",
    "model": "gpt-5.6-sol",
    "created_at": "2026-07-28T...Z",
    "updated_at": "2026-07-28T...Z",
    "last_prompt": "first 200 chars of the prompt that started this session"
  }
}
```

Read/write this file directly (it's just JSON) to look up a session_id by name, check
what a session was last doing, or prune stale entries — there's no separate CLI for it.
A `resume` pointing at a registered name automatically updates that entry's
`session_id`/`cwd`/`model`/`updated_at` on the next call only if that resume call *also*
passes a `name` — a bare resume (no `name`) doesn't touch the registry.

**Known limits:**
- Only tracks sessions dispatched through `claudex.py` (or the CLI directly, if the
  resulting session file happens to be the newest one at lookup time). Sessions started
  in the Codex desktop GUI app live in a completely separate session store and are not
  discoverable here.
- `find_session_file` identifies the right rollout file by "newest `.jsonl` under
  `~/.codex/sessions/` since dispatch start" — safe for one dispatch at a time, but two
  concurrent `claudex.py` calls could race and pick up each other's session file. Don't
  parallelize dispatches that both use `name` until this is addressed.

## Requirements

- `codex` CLI on PATH, already authenticated (`codex login` — works with a ChatGPT login,
  no separate API key needed)
- Python 3
