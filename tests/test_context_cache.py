import json
import tempfile
import unittest

from sai.hooks import handle_hook
from sai.store import Store


class ContextCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)
        self.store.create("Ari", "lover")

    def hook(self, event="UserPromptSubmit", text="Hello again", sid="s", **extra):
        result = handle_hook(dict(hook_event_name=event, session_id=sid, cwd="/project",
                                  prompt=text, **extra), self.store)
        return result.get("hookSpecificOutput", {}).get("additionalContext", "")

    def test_ordinary_followup_is_one_line_and_contains_current_counters(self):
        full = self.hook("SessionStart")
        self.assertIn("SAI_DATA_JSON=", full)
        compact = self.hook(prompt_id="one")
        self.assertNotIn("SAI_DATA_JSON=", compact)
        self.assertEqual(len(compact.splitlines()), 1)
        self.assertLess(len(compact), 1000)
        data = json.loads(compact.split("SAI_UPDATE_JSON=", 1)[1])
        self.assertEqual(data["conversation_turns"], 1)
        self.assertIn("Hello again", data["daily_memory"]["text"])

    def test_refreshes_after_profile_and_explicit_memory_changes(self):
        self.hook("SessionStart")
        self.store.profile(affection=70, personality="Dry wit")
        self.assertIn("Dry wit", self.hook(prompt_id="a"))
        self.store.remember("red notebook")
        self.assertIn("SAI_DATA_JSON=", self.hook(prompt_id="b"))

    def test_deleted_memory_refreshes_every_session_and_is_not_returned(self):
        note = self.store.remember("forgotten red notebook")
        self.hook("SessionStart", sid="a")
        self.hook("SessionStart", sid="b")
        self.store.forget(note["id"])
        for sid in ("a", "b"):
            context = self.hook(sid=sid, prompt_id=sid)
            self.assertIn("SAI_DATA_JSON=", context)
            self.assertNotIn("forgotten red notebook", context)

    def test_new_resume_compact_and_missing_identity_get_full_context(self):
        self.hook("SessionStart")
        self.hook(prompt_id="a")
        for source in ("resume", "compact"):
            self.assertIn("SAI_DATA_JSON=", self.hook("SessionStart", source=source))
        self.assertIn("SAI_DATA_JSON=", self.hook(sid="new", prompt_id="b"))
        self.assertIn("SAI_DATA_JSON=", self.hook(sid=None, prompt_id="c"))

    def test_off_and_character_switch_never_reuse_old_persona(self):
        self.hook("SessionStart")
        self.store.off()
        self.assertIn("SAI_MODE=OFF", self.hook())
        self.store.create("Bea", "male-friend")
        context = self.hook(prompt_id="b")
        self.assertIn("SAI_DATA_JSON=", context)
        self.assertIn('"name": "Bea"', context)
        self.assertNotIn('"name": "Ari"', context)


if __name__ == "__main__":
    unittest.main()
