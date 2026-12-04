import json
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from sai.cli import render
from sai.hooks import handle_hook
from sai.store import Store


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.character = self.store.create("Ari", "lover", boundaries=["hair"])

    def submit(self, text="We prepared the blue notebook today.", key="1", **extra):
        return handle_hook(dict(hook_event_name="UserPromptSubmit", session_id="s1",
                                prompt_id=key, prompt=text, **extra), self.store)

    def test_ten_hook_prompts_accumulate_visible_progress_and_daily_memory(self):
        for i in range(10):
            self.submit(key=str(i))
        state = self.store.status()
        self.assertEqual(state.get("conversation_turns", 0), 10)
        self.assertEqual((state["affection"], state["trust"]), (27, 42))
        self.assertEqual(state["turns_today"], 10)
        memories = self.store.memories()
        self.assertEqual(len(memories), 1)
        self.assertEqual(memories[0]["source"], "daily")
        self.assertIn("blue notebook", memories[0]["text"])
        self.assertIn("10", render(state))
        fresh = handle_hook(dict(hook_event_name="SessionStart", session_id="s2"), Store(self.tmp.name))
        self.assertIn("blue notebook", json.dumps(fresh))

    def test_prompt_id_replay_does_not_double_count_or_leak_across_characters(self):
        self.submit()
        before = self.store.status()
        self.submit()
        self.assertEqual(self.store.status(), before)
        self.store.create("B", "male-friend")
        self.submit()
        self.assertEqual(self.store.memories(), [])
        self.assertEqual(self.store.status().get("conversation_turns", 0), 0)

    def test_identical_messages_with_distinct_ids_count(self):
        self.submit(key="first")
        self.submit(key="second")
        self.assertEqual(self.store.status().get("conversation_turns", 0), 2)

    def test_blank_commands_and_off_do_not_count(self):
        self.submit(" ", "blank")
        self.submit("/sai status", "status")
        self.submit("/help", "slash")
        self.store.off()
        self.submit("Still working", "off")
        self.assertEqual(self.store.status().get("conversation_turns", 0), 0)
        self.assertEqual(self.store.memories(), [])

    def test_daily_deletion_stays_deleted_and_new_day_has_new_note(self):
        today = datetime(2026, 12, 5, 12).timestamp()
        with patch("sai.store.time.time", return_value=today):
            self.submit("Private note about blue notebook", "a")
            notes = self.store.memories()
            self.assertEqual(len(notes), 1)
            self.store.forget(notes[0]["id"])
            self.submit("Later today", "b")
            self.assertEqual(self.store.memories(), [])
        tomorrow = today + 86400
        with patch("sai.store.time.time", return_value=tomorrow):
            self.submit("A new morning", "c")
            notes = self.store.memories()
            self.assertEqual(len(notes), 1)
            self.assertIn("2026-12-06", notes[0]["text"])
            self.assertNotIn("blue notebook", json.dumps(notes))
            self.assertEqual(self.store.status()["turns_today"], 1)

    def test_memory_command_supplies_ids_and_text_to_host(self):
        entry = self.store.remember("I prefer jazz")
        result = self.submit("/sai memories")
        context = result["hookSpecificOutput"]["additionalContext"]
        self.assertIn(entry["id"], context)
        self.assertIn("I prefer jazz", context)

    def test_daily_memory_does_not_consume_explicit_capacity(self):
        self.submit()
        for i in range(100):
            self.store.remember(f"explicit {i}")
        self.assertEqual(len(self.store.memories()), 101)
        with self.assertRaisesRegex(ValueError, "limit"):
            self.store.remember("one too many")

    def test_talking_does_not_forgive_concern_or_reward_without_limit(self):
        self.store.act("tease", "hair")
        trust = self.store.status()["trust"]
        for i in range(25):
            self.submit(key=str(i))
        state = self.store.status()
        self.assertEqual(state["concern"], "hair")
        self.assertEqual(state["trust"], trust)
        self.assertEqual(state["affection"], 27)


if __name__ == "__main__":
    unittest.main()
