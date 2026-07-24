#!/usr/bin/env python3
"""stdin/stdout interface for dispatching a job to Codex CLI, callable from Claude
the same way Claude dispatches a subagent via the Agent tool.

Request (stdin, JSON):
  {
    "prompt": "...",              # required
    "cwd": "/abs/path",           # required - workspace root, becomes writable
    "sandbox": "workspace-write", # optional: read-only | workspace-write | danger-full-access
    "model": null,                # optional model override
    "timeout": 120                # optional seconds, default 120
  }

Response (stdout, JSON):
  {
    "ok": true,
    "message": "<codex's final agent message>",
    "tokens": 12345,
    "raw_tail": "<last ~2000 chars of raw output, for debugging>"
  }
  or on failure: {"ok": false, "error": "..."}

Usage:
  echo '{"prompt": "...", "cwd": "/mnt/c/.../applogger"}' | python3 codex_dispatch.py
"""
import json
import re
import subprocess
import sys


def main():
    try:
        req = json.loads(sys.stdin.read())
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "error": f"bad JSON on stdin: {e}"}))
        sys.exit(1)

    prompt = req.get("prompt")
    cwd = req.get("cwd")
    if not prompt or not cwd:
        print(json.dumps({"ok": False, "error": "prompt and cwd are required"}))
        sys.exit(1)

    sandbox = req.get("sandbox", "workspace-write")
    timeout = req.get("timeout", 120)
    model = req.get("model")

    cmd = ["codex", "exec", "-s", sandbox, "-C", cwd, "--skip-git-repo-check"]
    if model:
        cmd += ["-m", model]
    cmd.append(prompt)

    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL
        )
    except subprocess.TimeoutExpired:
        print(json.dumps({"ok": False, "error": f"codex exec timed out after {timeout}s"}))
        sys.exit(1)

    # Strip ANSI escape sequences (color/dim codes) before parsing.
    ansi_re = re.compile(r"\x1b\[[0-9;]*m")
    out = ansi_re.sub("", proc.stdout).strip()
    err = ansi_re.sub("", proc.stderr)

    if proc.returncode != 0:
        print(json.dumps({"ok": False, "error": f"codex exec exited {proc.returncode}", "stderr": err[-2000:]}))
        sys.exit(1)

    # codex streams the full transcript (including "tokens used") to stderr;
    # stdout carries only the final agent message.
    tok_match = re.search(r"tokens used\s*\n\s*([\d,]+)", err)
    tokens = int(tok_match.group(1).replace(",", "")) if tok_match else None
    message = out

    print(json.dumps({
        "ok": True,
        "message": message,
        "tokens": tokens,
        "raw_tail": out[-2000:],
    }))


if __name__ == "__main__":
    main()
