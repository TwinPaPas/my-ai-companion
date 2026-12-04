import contextlib
import io
import json
import tempfile
import unittest
from unittest.mock import patch

from sai.cli import main, parser
from sai.context import build_context
from sai.engine import new_character
from sai.store import Store


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.store = Store(self.tmp.name)

    def cli(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            try:
                code = main(["--home", self.tmp.name, "--json", *args])
            except SystemExit as exc:
                code = exc.code
        return code, output.getvalue()

    def test_free_profile_and_work_role_reach_model_context(self):
        code, output = self.cli("create", "하루", "--role", "lover", "--mode", "work",
                                "--personality", "다정하지만 숫자에는 엄격해요",
                                "--speech-style", "짧은 존댓말", "--address", "대표님",
                                "--occupation", "재무장관", "--relationship-context", "오래 함께한 연인",
                                "--initial-affection", "70", "--initial-trust", "80")
        self.assertEqual(code, 0, output)
        state = self.store.status()
        self.assertEqual((state["affection"], state["trust"]), (70, 80))
        data = json.loads(build_context(state).split("SAI_DATA_JSON=", 1)[1])
        self.assertEqual(data["personality"], "다정하지만 숫자에는 엄격해요")
        self.assertEqual(data["occupation"], "재무장관")
        self.assertEqual(data["speech_style"], "짧은 존댓말")
        self.assertEqual(data["address"], "대표님")
        self.assertEqual(data["role"], "lover")
        self.assertEqual(data["mode"], "work")
        self.assertNotEqual(state["stage"], "getting-to-know-you")
        self.store.act("water")
        self.assertNotEqual(self.store.status()["stage"], "getting-to-know-you")

    def test_profile_edits_preserve_identity_memories_and_off(self):
        original = self.store.create("Ari", "lover")
        self.store.remember("blue notebook")
        self.store.off()
        code, output = self.cli("profile", "--personality", "Quiet wit", "--occupation", "Finance lead",
                                "--mode", "work", "--affection", "60", "--trust", "75")
        self.assertEqual(code, 0, output)
        state = self.store.status()
        self.assertEqual(state["id"], original["id"])
        self.assertFalse(state["enabled"])
        self.assertEqual(state["personality"], "Quiet wit")
        self.assertEqual(state["affection"], 60)
        self.assertEqual(self.store.memories()[0]["text"], "blue notebook")

    def test_invalid_initial_or_profile_scores_do_not_mutate(self):
        self.store.create("Ari", "lover")
        before = self.store.status()
        for command, flag, value in [("create", "--initial-affection", "101"),
                                      ("create", "--initial-trust", "-1"),
                                      ("profile", "--trust", "1.5")]:
            args = [command] + (["Bad", "--role", "lover"] if command == "create" else [])
            code, _ = self.cli(*args, flag, value)
            self.assertNotEqual(code, 0)
            self.assertEqual(self.store.status(), before)

    def test_legacy_state_still_builds_context(self):
        state = new_character("Old", "lover")
        for key in ("personality", "speech_style", "address", "occupation", "relationship_context", "mode"):
            state.pop(key, None)
        self.assertIn('"name": "Old"', build_context(state))

    def test_sentence_personality_is_accepted_without_menu_retry(self):
        answers = ["하루", "1", "Calm, but Teasing", "", "", "짧은 존댓말", "대표님",
                   "work", "재무장관", "오래 함께한 연인", "70", "80", "/quit"]
        out = io.StringIO()
        with patch("builtins.input", side_effect=answers), \
                patch("sai.backends.resolve_executable", return_value="fixture"), \
                contextlib.redirect_stdout(out):
            try:
                code = main(["--home", self.tmp.name, "start", "--backend", "claude"])
            except StopIteration:
                self.fail("Sentence personality was rejected or setup asked unexpected questions")
        self.assertEqual(code, 0)
        self.assertEqual(self.store.status().get("personality"), "Calm, but Teasing")
        self.assertEqual(self.store.status()["trust"], 80)


if __name__ == "__main__":
    unittest.main()
