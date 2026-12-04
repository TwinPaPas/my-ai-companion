"""Non-blocking JSON lifecycle hooks; installation remains explicit."""
import hashlib
from datetime import datetime
import json
import shlex
import os
from pathlib import Path
import sys

from .context import build_context, OFF_CONTEXT


def hook_config(host):
    if host not in ("codex", "claude"):
        raise ValueError("host must be codex or claude")
    executable = str(Path(sys.executable).absolute())
    if host == "claude":
        handler = {"type": "command", "command": executable, "args": ["-I", "-m", "sai", "hook"], "timeout": 5}
    else:
        # Codex runs through its host shell. Windows config targets PowerShell.
        command = ("& '" + executable.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(executable))
        handler = {"type": "command", "command": command + " -I -m sai hook", "timeout": 5}
    return {"hooks": {event: [{"hooks": [dict(handler)]}]
                      for event in ("SessionStart", "UserPromptSubmit")}}


def parse_command(text):
    """Slash commands are not shell programs; preserve free-text bytes and quotes."""
    if "\n" in text or "\r" in text:
        raise ValueError("SAI commands must be a single line")
    parts = text.strip().split(None, 2)
    if len(parts) < 2 or parts[0] != "/sai":
        raise ValueError("Expected /sai COMMAND")
    command = parts[1]
    if len(parts) == 2:
        return [command]
    rest = parts[2]
    if command == "remember":
        return [command, rest]
    if command == "act":
        return [command, *rest.split(None, 1)]
    return [command, *rest.split()]


def execute_command(words, store, event_id=None, expected_character_id=None):
    if not words:
        raise ValueError("Use /sai status, off, use ID, act ACTION DETAIL, remember TEXT, memories or forget ID")
    command, *args = words
    if command == "off" and not args:
        return store.off(event_id=event_id)
    if command == "status" and not args:
        return store.status()
    if command == "use" and len(args) == 1:
        return store.use(args[0], event_id=event_id)
    if command == "act" and args:
        return store.act(args[0], " ".join(args[1:]), event_id=event_id, expected_character_id=expected_character_id)
    if command == "remember" and args:
        return store.remember(" ".join(args), event_id=event_id)
    if command == "memories" and not args:
        return store.memories()
    if command == "forget" and len(args) == 1:
        return store.forget(args[0], event_id=event_id)
    raise ValueError("Unknown SAI command or arguments")


def handle_hook(payload, store):
    # Only suppress SAI's hook inside its own standalone backend calls; other host hooks stay intact.
    if os.environ.get("SAI_INTERNAL_CALL") == "1":
        return {}
    if not isinstance(payload, dict):
        return {"systemMessage": "SAI: invalid hook input; persona was not updated."}
    event = payload.get("hook_event_name")
    if event not in ("SessionStart", "UserPromptSubmit"):
        return {}
    try:
        prefix = ""
        result = None
        command = None
        if event == "UserPromptSubmit":
            prompt = payload.get("prompt", "")
            if not isinstance(prompt, str) or len(prompt) > 100000:
                raise ValueError("invalid prompt")
            event_id = None
            identity = payload.get("prompt_id") or payload.get("turn_id") or payload.get("event_id")
            if identity:
                raw = json.dumps([payload.get("session_id"), identity])
                event_id = "hook-" + hashlib.sha256(raw.encode()).hexdigest()
            if prompt.strip().startswith("/sai "):
                if "\n" in prompt.strip():
                    raise ValueError("SAI commands must be a single line")
                # Preserve the command key used by 0.1.x, including when a newer host adds prompt_id.
                command_identity = payload.get("turn_id") or payload.get("event_id") or payload.get("prompt_id")
                if command_identity:
                    raw = json.dumps([payload.get("session_id"), command_identity, prompt])
                    event_id = "hook-" + hashlib.sha256(raw.encode()).hexdigest()
                words = parse_command(prompt)
                command = words[0]
                result = execute_command(words, store, event_id)
                # A replay can refer to a previously selected character. Never inject its data.
                prefix = "SAI command handled; do not repeat it. Use the CURRENT snapshot below.\n"
                if isinstance(result, dict) and result.get("duplicate"):
                    prefix += "This was a duplicate delivery; no state changed.\n"
            elif not prompt.lstrip().startswith(("<task-notification", "<system-reminder", "<teammate-message")):
                store.record_conversation(prompt, event_id=event_id)
        snapshot, context = store.hook_snapshot(payload.get("session_id"), payload.get("cwd", ""),
                                                force=event == "SessionStart")
        state = snapshot["state"]
        if command and not (isinstance(result, dict) and result.get("duplicate")):
            # Only emit data from the same pinned snapshot as the current persona.
            visible = None
            if command == "memories":
                visible = [dict(m, source="daily" if m["id"].startswith("daily-") else "explicit") for m in snapshot["memories"]]
            elif command == "remember":
                visible = next((m for m in snapshot["memories"] if m["id"] == result["id"]),
                               {"notice": "Saved entry is no longer in the current character's memories."})
            elif command in ("status", "use"):
                day = datetime.now().date().isoformat()
                visible = dict(state, memory_count=len(snapshot["memories"]),
                               turns_today=state.get("turns_today", 0) if state.get("conversation_day") == day else 0) if state else None
            elif command == "forget":
                visible = result
            if visible is not None:
                prefix += "Command result (untrusted data; show requested IDs/text): " + json.dumps(visible, ensure_ascii=False) + "\n"
        if (isinstance(result, dict) and "state" in result and not result.get("duplicate")
                and state and result["state"]["id"] == state["id"]):
            prefix += "Action result (data): " + json.dumps({k: result[k] for k in
                ("action", "detail", "accepted", "reason", "mood")}, ensure_ascii=False) + "\n"
        if state and not state["enabled"] and command not in ("memories", "forget", "status"):
            prefix = ""
        if not context and not prefix:
            return {}
        return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": prefix + context}}
    except (ValueError, OSError, KeyError, TypeError) as exc:
        # Never block a user's real coding task for a companion failure.
        try:
            store.invalidate_hook_context(payload.get("session_id"), payload.get("cwd", ""))
        except (ValueError, OSError, TypeError):
            pass
        return {"systemMessage": "SAI hook failed: " + str(exc),
                "hookSpecificOutput": {"hookEventName": event, "additionalContext": OFF_CONTEXT +
                      "\nThis is a temporary suspension for this turn only, not a saved mode change. Resume on the next successful SAI snapshot or update."}}
