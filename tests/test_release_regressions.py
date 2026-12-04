import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sai.backends import CLIBackend
from sai.chat import Conversation
from sai.hooks import handle_hook
from sai.store import Store


class ReleaseRegressions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.a = self.store.create("A", "lover")

    def hook(self, text="Hello", **extra):
        return handle_hook(dict(hook_event_name="UserPromptSubmit", session_id="s", prompt=text, **extra), self.store)

    def test_legacy_consumed_command_is_not_replayed_after_character_switch(self):
        prompt = "/sai remember A private fact"
        legacy = "hook-" + hashlib.sha256(json.dumps(["s", "old-turn", prompt]).encode()).hexdigest()
        self.store.remember("A private fact", event_id=legacy)
        self.store.create("B", "male-friend")
        self.hook(prompt, turn_id="old-turn", prompt_id="new-host-id")
        self.assertEqual(self.store.memories(), [])

    def test_command_read_does_not_mix_old_memory_with_new_character(self):
        self.store.remember("A-only private fact")
        original = self.store.memories
        def switching():
            result = original()
            self.store.create("B", "male-friend")
            return result
        with patch.object(self.store, "memories", side_effect=switching):
            output = self.hook("/sai memories")
        context = output["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("A-only private fact", context)
        self.assertIn('"name": "B"', context)

    def test_off_and_temporary_error_require_full_persona_recovery(self):
        self.hook(prompt_id="a")
        self.hook("/sai off", prompt_id="b")
        self.store.use(self.a["id"])
        after_off = self.hook(prompt_id="c")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("SAI_DATA_JSON=", after_off)
        self.hook("/sai nonexistent", prompt_id="d")
        after_error = self.hook(prompt_id="e")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("SAI_DATA_JSON=", after_error)

    def test_windows_multiline_input_counts_and_stores_normalized_excerpt(self):
        result = self.hook("First line\r\nSecond line", prompt_id="crlf")
        self.assertNotIn("systemMessage", result)
        self.assertEqual(self.store.status().get("conversation_turns", 0), 1)
        self.assertIn("First line Second line", self.store.memories()[0]["text"])

    def test_profile_and_ordinary_growth_recalculate_stage_and_mood(self):
        self.store.profile(affection=59, trust=59)
        for i in range(5):
            self.hook(prompt_id=str(i))
        state = self.store.status()
        self.assertEqual((state["affection"], state["trust"]), (60, 60))
        self.assertEqual((state["stage"], state["mood"]), ("familiar", "comfortable"))

    def test_internal_native_model_hooks_do_not_count_or_save_internal_prompts(self):
        # A subprocess behaves like a native CLI dispatching its installed SAI hook.
        child = """import json,sys
from sai.hooks import handle_hook
from sai.store import Store
prompt=sys.stdin.read()
handle_hook({'hook_event_name':'UserPromptSubmit','session_id':'native','prompt':prompt}, Store())
reply='{"action":"talk","detail":""}' if prompt.startswith('You are classifying') else 'Good to see you.'
print(json.dumps({'result':reply}))
"""
        with patch.dict(os.environ, {"SAI_HOME": self.tmp.name}), \
                patch("sai.backends.build_command", return_value=[sys.executable, "-B", "-c", child]):
            Conversation(self.store, CLIBackend("claude")).turn("My real notebook is blue")
        self.assertEqual(self.store.status()["conversation_turns"], 1)
        notes = json.dumps(self.store.memories())
        self.assertIn("My real notebook is blue", notes)
        self.assertNotIn("classifying", notes)
        self.assertNotIn("Reply directly", notes)
        self.assertNotIn("SAI_INTERNAL_CALL", os.environ)

    def test_forgotten_day_is_not_resent_from_standalone_history(self):
        prompts = []
        class Backend:
            def generate(self, prompt):
                prompts.append(prompt)
                return '{"action":"talk","detail":""}' if prompt.startswith("You are classifying") else "A reply"
        convo = Conversation(self.store, Backend())
        convo.turn("Private archived notebook sentence")
        self.store.forget(self.store.memories()[0]["id"])
        convo.turn("A new question")
        self.assertNotIn("Private archived notebook sentence", prompts[-1])
        # Deletion suppresses forwarding, not the user's local archive.
        self.assertIn("Private archived notebook sentence", json.dumps(self.store.history()))

    def test_successful_standalone_reply_and_count_commit_together(self):
        # A real SQLite failure while writing the daily note must roll back history too.
        with self.store.connection(True) as db:
            db.execute("CREATE TRIGGER fail_daily BEFORE INSERT ON memories WHEN NEW.id LIKE 'daily-%' "
                       "BEGIN SELECT RAISE(ABORT, 'daily note blocked'); END")
        class Backend:
            def generate(self, prompt):
                return '{"action":"talk","detail":""}' if prompt.startswith("You are classifying") else "A reply"
        with self.assertRaises(ValueError):
            Conversation(self.store, Backend()).turn("One successful conversation")
        self.assertEqual(self.store.history(), [])
        self.assertEqual(self.store.status()["conversation_turns"], 0)

    def test_list_and_use_do_not_label_yesterdays_count_as_today(self):
        yesterday = datetime.now().timestamp() - 86400
        self.store.record_conversation("Yesterday", now=yesterday)
        self.assertEqual(self.store.list()[0].get("turns_today"), 0)
        self.assertEqual(self.store.use(self.a["id"]).get("turns_today"), 0)


if __name__ == "__main__":
    unittest.main()
