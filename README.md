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
```

### Request (stdin, JSON)

| field     | required | default            | notes                                              |
|-----------|----------|--------------------|-----------------------------------------------------|
| `prompt`  | yes      | —                  | instructions for Codex                             |
| `cwd`     | yes      | —                  | working root; passed as `-C`, becomes writable      |
| `sandbox` | no       | `workspace-write`  | `read-only` \| `workspace-write` \| `danger-full-access` |
| `model`   | no       | codex's own default| overrides `-m`                                     |
| `timeout` | no       | `120`              | seconds                                             |

### Response (stdout, JSON)

```json
{"ok": true, "message": "<codex's final agent message>", "tokens": 2141, "raw_tail": "..."}
```

On failure: `{"ok": false, "error": "..."}` (with `stderr` tail included when it's a
nonzero exit).

## Requirements

- `codex` CLI on PATH, already authenticated (`codex login` — works with a ChatGPT login,
  no separate API key needed)
- Python 3
