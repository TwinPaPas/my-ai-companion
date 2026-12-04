"""Transactional local state shared by CLI processes and host sessions."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import time
import uuid

from .engine import apply_action, checked_text, new_character, profile_values, refresh_relationship

SCHEMA = """
CREATE TABLE IF NOT EXISTS characters (id TEXT PRIMARY KEY, state TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, character_id TEXT NOT NULL, result TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS memories (id TEXT PRIMARY KEY, character_id TEXT NOT NULL, text TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS turns (id INTEGER PRIMARY KEY, character_id TEXT NOT NULL, user TEXT NOT NULL, reply TEXT NOT NULL, created REAL NOT NULL);
"""
SCHEMA_COLUMNS = {
    "characters": [("id", "TEXT", 0, 1), ("state", "TEXT", 1, 0)],
    "meta": [("key", "TEXT", 0, 1), ("value", "TEXT", 1, 0)],
    "events": [("id", "TEXT", 0, 1), ("character_id", "TEXT", 1, 0), ("result", "TEXT", 1, 0)],
    "memories": [("id", "TEXT", 0, 1), ("character_id", "TEXT", 1, 0), ("text", "TEXT", 1, 0), ("created", "REAL", 1, 0)],
    "turns": [("id", "INTEGER", 0, 1), ("character_id", "TEXT", 1, 0), ("user", "TEXT", 1, 0), ("reply", "TEXT", 1, 0), ("created", "REAL", 1, 0)],
}


class Store:
    def __init__(self, home=None):
        self.home = Path(home or os.environ.get("SAI_HOME") or Path.home() / ".sai").expanduser()
        self.path = self.home / "state.db"

    @contextmanager
    def connection(self, write=False):
        if not self.path.exists() and not write:
            yield None
            return
        if write:
            self.home.mkdir(parents=True, exist_ok=True, mode=0o700)
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version not in (0, 1):
                raise ValueError(f"Unsupported state schema {version}; data left untouched")
            if version == 0:
                tables = db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
                if tables or not write:
                    raise ValueError("Unknown state schema; data left untouched")
                for statement in SCHEMA.split(";"):
                    if statement.strip():
                        db.execute(statement)
                db.execute("PRAGMA user_version=1")
            for table, expected in SCHEMA_COLUMNS.items():
                columns = [(r[1], r[2], r[3], r[5]) for r in db.execute(f"PRAGMA table_info({table})")]
                if columns != expected:
                    raise ValueError("Unknown state schema shape; data left untouched")
            yield db
            if write:
                db.commit()
        except sqlite3.DatabaseError as exc:
            db.rollback()
            raise ValueError("Cannot read/write state database; data was not reset") from exc
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _selected(db, require_enabled=False, expected_character_id=None):
        if db is None:
            return None
        meta = dict(db.execute("SELECT key,value FROM meta").fetchall())
        row = db.execute("SELECT state FROM characters WHERE id=?", (meta.get("active", ""),)).fetchone()
        if row is None:
            return None
        try:
            state = json.loads(row["state"])
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("Invalid character data; data left untouched") from exc
        state["enabled"] = meta.get("enabled") == "1"
        if expected_character_id and state["id"] != expected_character_id:
            raise ValueError("Character changed during the turn; no cross-character update allowed")
        if require_enabled and not state["enabled"]:
            raise ValueError("SAI is off; use a character to resume")
        return state

    @staticmethod
    def _meta(db, key, value):
        db.execute("INSERT INTO meta(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))

    def create(self, name, role, temperament="playful", **kwargs):
        state = new_character(name, role, temperament, **kwargs)
        with self.connection(True) as db:
            db.execute("INSERT INTO characters VALUES(?,?)", (state["id"], json.dumps(state, ensure_ascii=False)))
            self._meta(db, "active", state["id"])
            self._meta(db, "enabled", "1")
        return dict(state, enabled=True)

    def status(self):
        with self.connection() as db:
            state = self._selected(db)
            if state:
                day = datetime.fromtimestamp(time.time()).date().isoformat()
                state["conversation_turns"] = state.get("conversation_turns", 0)
                state["turns_today"] = state.get("turns_today", 0) if state.get("conversation_day") == day else 0
                state["memory_count"] = db.execute("SELECT count(*) FROM memories WHERE character_id=?", (state["id"],)).fetchone()[0]
                row = db.execute("SELECT id,text,created FROM memories WHERE id=?", (f"daily-{day}-{state['id']}",)).fetchone()
                state["daily_memory"] = dict(row, source="daily") if row else None
            return state

    def list(self):
        with self.connection() as db:
            if db is None:
                return []
            selected = self._selected(db)
            states = [json.loads(row[0]) for row in db.execute("SELECT state FROM characters ORDER BY rowid")]
            for state in states:
                state["enabled"] = bool(selected and selected["enabled"] and selected["id"] == state["id"])
            return [self._today_counts(state) for state in states]

    @staticmethod
    def _today_counts(state):
        if state is None:
            return None
        day = datetime.fromtimestamp(time.time()).date().isoformat()
        return dict(state, conversation_turns=state.get("conversation_turns", 0),
                    turns_today=state.get("turns_today", 0) if state.get("conversation_day") == day else 0)

    def profile(self, **changes):
        values = profile_values(changes)
        if not values:
            return self.status()
        with self.connection(True) as db:
            state = self._selected(db)
            if not state:
                raise ValueError("Create a character first")
            state.update(values)
            state["profile_revision"] = state.get("profile_revision", 0) + 1
            refresh_relationship(state)
            db.execute("UPDATE characters SET state=? WHERE id=?", (json.dumps(state, ensure_ascii=False), state["id"]))
            return state

    def _mutate(self, command, args, event_id=None, expected_character_id=None):
        with self.connection(True) as db:
            key = None
            if event_id:
                key = "command:" + checked_text(event_id, "event_id", 256, False)
                old = db.execute("SELECT result FROM events WHERE id=?", (key,)).fetchone()
                if old:
                    value = json.loads(old[0])
                    return dict(value, duplicate=True) if isinstance(value, dict) else value
            state = self._selected(db, expected_character_id=expected_character_id)
            result = self._apply(db, command, args, state)
            if key:
                db.execute("INSERT INTO events VALUES(?,?,?)",
                           (key, state["id"] if state else "", json.dumps(result, ensure_ascii=False)))
            return result

    def _apply(self, db, command, args, state):
        if command == "use":
            character_id = args[0]
            if not db.execute("SELECT 1 FROM characters WHERE id=?", (character_id,)).fetchone():
                raise ValueError("Unknown character id; run sai list")
            self._meta(db, "active", character_id)
            self._meta(db, "enabled", "1")
            return self._selected(db)
        if command == "off":
            self._meta(db, "enabled", "0")
            return self._selected(db)
        if not state:
            raise ValueError("Create a character first")
        if command != "forget" and not state["enabled"]:
            raise ValueError("SAI is off; use a character to resume")
        if command == "act":
            action, detail, now = args
            new, result = apply_action(state, action, detail, now)
            result.update(state=new, duplicate=False)
            db.execute("UPDATE characters SET state=? WHERE id=?", (json.dumps(new, ensure_ascii=False), state["id"]))
            return result
        if command == "remember":
            text = checked_text(args[0], "memory", 500, False)
            count = db.execute("SELECT count(*) FROM memories WHERE character_id=? AND id NOT LIKE 'daily-%'", (state["id"],)).fetchone()[0]
            if count >= 100:
                raise ValueError("Memory limit reached (100); forget an old entry first")
            entry = {"id": uuid.uuid4().hex[:12], "text": text, "created": time.time()}
            db.execute("INSERT INTO memories VALUES(?,?,?,?)", (entry["id"], state["id"], text, entry["created"]))
            return entry
        if command == "forget":
            result = db.execute("DELETE FROM memories WHERE id=? AND character_id=?", (args[0], state["id"]))
            if not result.rowcount:
                raise ValueError("Unknown memory id")
            if args[0].startswith("daily-"):
                # Remove the excerpt buffer too; never recreate a forgotten day's note.
                self._meta(db, "daily:" + args[0], json.dumps({"forgotten": True}))
            self._meta(db, "memory_revision:" + state["id"], uuid.uuid4().hex)
            return {"forgotten": args[0]}
        raise ValueError("Unknown mutation")

    def use(self, character_id, event_id=None):
        return self._today_counts(self._mutate("use", (character_id,), event_id))

    def off(self, event_id=None):
        if not self.path.exists() and not event_id:
            return None
        return self._mutate("off", (), event_id)

    def act(self, action, detail="", event_id=None, now=None, expected_character_id=None):
        return self._mutate("act", (action, detail, now), event_id, expected_character_id)

    def remember(self, text, event_id=None):
        return self._mutate("remember", (text,), event_id)

    def memories(self):
        with self.connection() as db:
            state = self._selected(db)
            if not state:
                return []
            return [dict(row, source="daily" if row["id"].startswith("daily-") else "explicit")
                    for row in db.execute("SELECT id,text,created FROM memories WHERE character_id=? ORDER BY created", (state["id"],))]

    def forget(self, memory_id, event_id=None):
        return self._mutate("forget", (memory_id,), event_id)

    def record_conversation(self, user, event_id=None, now=None, expected_character_id=None,
                            reward_affection=True):
        """Record submitted user text, never infer facts or invent an assistant reply."""
        user = checked_text(user, "user message", 100000)
        if not user or user.startswith("/") or not self.path.exists():
            return {"recorded": False}
        now = time.time() if now is None else float(now)
        with self.connection(True) as db:
            return self._record_conversation(db, user, event_id, now, expected_character_id, reward_affection)

    def _record_conversation(self, db, user, event_id, now, expected_character_id, reward_affection):
        day = datetime.fromtimestamp(now).date().isoformat()
        key = "conversation:" + checked_text(event_id, "event_id", 256, False) if event_id else None
        if key and db.execute("SELECT 1 FROM events WHERE id=?", (key,)).fetchone():
            return {"recorded": False, "duplicate": True}
        state = self._selected(db, expected_character_id=expected_character_id)
        if key:
            db.execute("INSERT INTO events VALUES(?,?,?)", (key, state["id"] if state else "", "{}"))
        if not state or not state["enabled"]:
            return {"recorded": False}
        if state.get("conversation_day") != day:
            state["conversation_day"], state["turns_today"] = day, 0
        state["conversation_turns"] = state.get("conversation_turns", 0) + 1
        state["turns_today"] += 1
        if state["turns_today"] in (5, 10):
            if reward_affection:
                state["affection"] = min(100, state["affection"] + 1)
                state["xp"] += 1
            if not state["concern"]:
                state["trust"] = min(100, state["trust"] + 1)
        refresh_relationship(state)
        db.execute("UPDATE characters SET state=? WHERE id=?", (json.dumps(state, ensure_ascii=False), state["id"]))
        memory_id = f"daily-{day}-{state['id']}"
        meta_key = "daily:" + memory_id
        row = db.execute("SELECT value FROM meta WHERE key=?", (meta_key,)).fetchone()
        saved = json.loads(row[0]) if row else {}
        if not saved.get("forgotten"):
            excerpt = " ".join(user.split())[:120]
            excerpts = [s for s in saved.get("excerpts", []) if s != excerpt]
            excerpts = (excerpts + [excerpt])[-3:]
            self._meta(db, meta_key, json.dumps({"excerpts": excerpts}, ensure_ascii=False))
            text = f"{day} | {state['turns_today']} user turns | User excerpts: " + " | ".join(excerpts)
            db.execute("INSERT INTO memories VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET text=excluded.text,created=excluded.created",
                       (memory_id, state["id"], text, now))
        return {"recorded": True, "conversation_turns": state["conversation_turns"]}

    def snapshot(self, expected_character_id=None):
        """One read transaction pins state, memories and history to the same character."""
        with self.connection() as db:
            return self._snapshot(db, expected_character_id)

    def _snapshot(self, db, expected_character_id=None):
        state = self._selected(db, bool(expected_character_id), expected_character_id)
        if not state:
            if expected_character_id:
                raise ValueError("Character no longer selected")
            return {"state": None, "memories": [], "history": []}
        memories = [dict(row) for row in db.execute("SELECT id,text,created FROM memories WHERE character_id=? ORDER BY created", (state["id"],))]
        rows = db.execute("SELECT user,reply,created FROM turns WHERE character_id=? ORDER BY id DESC LIMIT 8", (state["id"],)).fetchall()
        history = []
        for row in reversed(rows):
            day = datetime.fromtimestamp(row["created"]).date().isoformat()
            tombstone = db.execute("SELECT value FROM meta WHERE key=?", (f"daily:daily-{day}-{state['id']}",)).fetchone()
            if tombstone and json.loads(tombstone[0]).get("forgotten"):
                continue
            history.append({"user": row["user"], "reply": row["reply"]})
        return {"state": state, "memories": memories, "history": history}

    def hook_snapshot(self, session_id=None, cwd="", force=False):
        """Pin the current character and its session cache in one transaction."""
        from .context import build_context, build_update, GUIDANCE
        with self.connection(write=self.path.exists()) as db:
            snapshot = self._snapshot(db)
            state, memories = snapshot["state"], snapshot["memories"]
            full = build_context(state, memories, self.home)
            if not state or not isinstance(session_id, str) or not session_id:
                return snapshot, full
            key = self._context_key(session_id, cwd)
            if not state["enabled"]:
                db.execute("DELETE FROM meta WHERE key=?", (key,))
                return snapshot, full
            day = datetime.fromtimestamp(time.time()).date().isoformat()
            daily_id = f"daily-{day}-{state['id']}"
            today = next((m for m in memories if m["id"] == daily_id), None)
            # Dynamic gauges and today's note are delivered as deltas, not a reason to repeat guidance.
            dynamic = {"conversation_turns", "conversation_day", "turns_today", "affection", "trust", "xp",
                       "needs", "updated_at", "last_reward", "reward_day", "rewards_today"}
            stable = {k: v for k, v in state.items() if k not in dynamic}
            revision = db.execute("SELECT value FROM meta WHERE key=?", ("memory_revision:" + state["id"],)).fetchone()
            signature = json.dumps([GUIDANCE, stable, day, revision[0] if revision else "",
                                    [{"id": m["id"], "text": m["text"]} for m in memories if m["id"] != daily_id]],
                                   ensure_ascii=False, sort_keys=True)
            digest = hashlib.sha256(signature.encode()).hexdigest()
            previous = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            self._meta(db, key, digest)
            db.execute("DELETE FROM meta WHERE key IN (SELECT key FROM meta WHERE key LIKE 'context:%' ORDER BY rowid DESC LIMIT -1 OFFSET 128)")
            if force or previous is None or previous[0] != digest:
                return snapshot, full
            return snapshot, build_update(state, today, day)

    @staticmethod
    def _context_key(session_id, cwd):
        return "context:" + hashlib.sha256(json.dumps([session_id, cwd], sort_keys=True).encode()).hexdigest()

    def invalidate_hook_context(self, session_id, cwd=""):
        if self.path.exists():
            with self.connection(True) as db:
                db.execute("DELETE FROM meta WHERE key=?", (self._context_key(session_id, cwd),))

    def add_turn(self, character_id, user, reply):
        user = checked_text(user, "user message", 8000, False)
        reply = checked_text(reply, "reply", 16000, False)
        with self.connection(True) as db:
            current = self._selected(db, True)
            if not current or current["id"] != character_id:
                raise ValueError("Character changed while the reply was generated; reply was not saved")
            now = time.time()
            db.execute("INSERT INTO turns(character_id,user,reply,created) VALUES(?,?,?,?)", (character_id, user, reply, now))
            if not user.startswith("/"):
                self._record_conversation(db, user, None, now, character_id, False)

    def history(self, limit=8):
        with self.connection() as db:
            state = self._selected(db)
            if not state:
                return []
            rows = db.execute("SELECT user,reply FROM turns WHERE character_id=? ORDER BY id DESC LIMIT ?", (state["id"], max(0, min(20, limit)))).fetchall()
            return [dict(row) for row in reversed(rows)]
