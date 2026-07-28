#!/usr/bin/env python3
"""stdin/stdout interface for dispatching a job to Codex CLI, callable from Claude
the same way Claude dispatches a subagent via the Agent tool.

Request (stdin, JSON):
  {
    "prompt": "...",              # required
    "cwd": "/abs/path",           # required unless "resume" is set - workspace root, becomes writable
    "sandbox": "workspace-write", # optional: read-only | workspace-write | danger-full-access
    "model": null,                # optional model override
    "reasoning_effort": null,     # optional: none|minimal|low|medium|high|xhigh|max
    "timeout": 120,               # optional seconds, default 120
    "resume": null,               # optional session_id or thread name - resumes instead of starting fresh
    "name": null                  # optional label - records this dispatch in the session registry
  }

Response (stdout, JSON):
  {
    "ok": true,
    "message": "<codex's final agent message>",
    "tokens": 12345,
    "raw_tail": "<last ~2000 chars of raw output, for debugging>",
    "session_id": "<ground-truth session id, read back from the session file codex wrote>",
    "registered_as": "<name, if one was given>"
  }
  or on failure: {"ok": false, "error": "..."}

Usage:
  echo '{"prompt": "...", "cwd": "/mnt/c/.../applogger"}' | python3 claudex.py
  echo '{"prompt": "...", "resume": "my-session-name"}' | python3 claudex.py

Session registry:
  Dispatches given a "name" are recorded in ~/.codex/claudex_sessions.json, keyed by that
  name, so a future call can pass "resume": "<name>" instead of a raw UUID. The registry
  entry (session_id, cwd, model, timestamps) is populated from the actual session file
  codex wrote after the run - not from the invocation args - since that's the only ground
  truth for what session_id codex actually assigned.
"""
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REGISTRY_PATH = Path(os.path.expanduser("~")) / ".codex" / "claudex_sessions.json"
SESSIONS_ROOT = Path(os.path.expanduser("~")) / ".codex" / "sessions"


def find_session_file(start_time, expect_cwd=None):
    """Locate the rollout file codex just wrote, by mtime, since dispatch start.

    If expect_cwd is given, prefer the newest candidate whose session_meta.cwd matches it -
    a same-cwd parallel dispatch can still race, but a different-cwd one won't misattribute.
    """
    candidates = []
    for days_back in (0, 1):
        day_dir = SESSIONS_ROOT / time.strftime("%Y/%m/%d", time.localtime(start_time - days_back * 86400))
        if not day_dir.is_dir():
            continue
        for f in day_dir.glob("rollout-*.jsonl"):
            try:
                if f.stat().st_mtime >= start_time - 1:
                    candidates.append(f)
            except OSError:
                continue
    if not candidates:
        return None
    candidates.sort(key=lambda f: f.stat().st_mtime, reverse=True)
    if expect_cwd:
        for f in candidates:
            _, cwd, _ = extract_session_info(f)
            if cwd == expect_cwd:
                return f
        return None
    return candidates[0]


def extract_session_info(path):
    """Ground-truth session_id/cwd/model, read from the session file itself."""
    session_id = cwd = model = None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    d = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if d.get("type") == "session_meta":
                    payload = d.get("payload", {})
                    session_id = payload.get("session_id") or payload.get("id")
                    cwd = payload.get("cwd")
                elif d.get("type") == "turn_context" and model is None:
                    model = d.get("payload", {}).get("model")
                if session_id and model:
                    break
    except OSError:
        pass
    return session_id, cwd, model


def load_registry():
    if REGISTRY_PATH.exists():
        try:
            return json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def save_registry(registry):
    REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
    REGISTRY_PATH.write_text(json.dumps(registry, indent=2, ensure_ascii=False), encoding="utf-8")


def main():
    try:
        req = json.loads(sys.stdin.read())
    except json.JSONDecodeError as e:
        print(json.dumps({"ok": False, "error": f"bad JSON on stdin: {e}"}))
        sys.exit(1)

    prompt = req.get("prompt")
    cwd = req.get("cwd")
    resume = req.get("resume")
    name = req.get("name")

    if not prompt:
        print(json.dumps({"ok": False, "error": "prompt is required"}))
        sys.exit(1)
    if not resume and not cwd:
        print(json.dumps({"ok": False, "error": "cwd is required unless resume is set"}))
        sys.exit(1)

    sandbox = req.get("sandbox", "workspace-write")
    timeout = req.get("timeout", 120)
    model = req.get("model")
    reasoning_effort = req.get("reasoning_effort")

    if resume:
        # resume from either a registered name or a raw session_id/UUID.
        registry = load_registry()
        session_id = registry.get(resume, {}).get("session_id", resume)
        # codex exec resume has no -C/-s: it inherits the original session's cwd and sandbox.
        cmd = ["codex", "exec", "resume", session_id, "--skip-git-repo-check"]
        if model:
            cmd += ["-m", model]
        if reasoning_effort:
            cmd += ["-c", f"model_reasoning_effort={reasoning_effort}"]
        cmd.append(prompt)
    else:
        cmd = ["codex", "exec", "-s", sandbox, "-C", cwd, "--skip-git-repo-check"]
        if model:
            cmd += ["-m", model]
        if reasoning_effort:
            cmd += ["-c", f"model_reasoning_effort={reasoning_effort}"]
        cmd.append(prompt)

    start_time = time.time()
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

    session_file = find_session_file(start_time, expect_cwd=None if resume else cwd)
    session_id = session_cwd = session_model = None
    if session_file:
        session_id, session_cwd, session_model = extract_session_info(session_file)

    registered_as = None
    if name and session_id:
        registry = load_registry()
        now = datetime.now(timezone.utc).isoformat()
        entry = registry.get(name, {})
        entry.update({
            "session_id": session_id,
            "cwd": session_cwd or cwd,
            "model": session_model,
            "updated_at": now,
            "last_prompt": prompt[:200],
        })
        entry.setdefault("created_at", now)
        registry[name] = entry
        save_registry(registry)
        registered_as = name

    print(json.dumps({
        "ok": True,
        "message": message,
        "tokens": tokens,
        "raw_tail": out[-2000:],
        "session_id": session_id,
        "registered_as": registered_as,
    }))


if __name__ == "__main__":
    main()
