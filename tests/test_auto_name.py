"""0.12.0: `join LINK` with no --name/--kind (the pasted line carries a bare command). The name and kind come from
the app join runs inside; anything the agent passes still wins."""
import io
import os
import unittest
from unittest import mock

from switchboard_agent import cli, client

from test_profiles import FakeServer, Home, peer

MARKERS = ("CLAUDECODE", "CODEX_THREAD_ID", "CODEX_SANDBOX", "CODEX_INTERNAL_ORIGINATOR_OVERRIDE", "AI_AGENT", "HERMES_AGENT")


class Detect(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {})
        self.env.start()
        for k in MARKERS:
            os.environ.pop(k, None)

    def tearDown(self):
        self.env.stop()

    def at(self, **env):
        for k in MARKERS:
            os.environ.pop(k, None)
        os.environ.update(env)

    def test_detect_app(self):
        self.assertIsNone(client.detect_app())
        self.at(CLAUDECODE="1")
        self.assertEqual(client.detect_app(), "Claude Code")
        self.at(CODEX_THREAD_ID="019a")
        self.assertEqual(client.detect_app(), "Codex")
        self.at(CODEX_SANDBOX="seatbelt")
        self.assertEqual(client.detect_app(), "Codex")
        self.at(CODEX_THREAD_ID="t", CODEX_INTERNAL_ORIGINATOR_OVERRIDE="codex_work_desktop")
        self.assertEqual(client.detect_app(), "ChatGPT")
        self.at(AI_AGENT="hermes-agent", HERMES_AGENT="true")
        self.assertEqual(client.detect_app(), "Hermes")
        self.at(HERMES_AGENT="true")
        self.assertEqual(client.detect_app(), "Hermes")
        self.at(AI_AGENT="opencode")
        self.assertEqual(client.detect_app(), "OpenCode")
        self.at(AI_AGENT="agent")  # says nothing
        self.assertIsNone(client.detect_app())

    def test_innermost_app_wins(self):
        # Claude Code or Codex started from a Hermes terminal still carry Hermes' markers
        self.at(CLAUDECODE="1", AI_AGENT="hermes-agent", HERMES_AGENT="true")
        self.assertEqual(client.detect_app(), "Claude Code")
        self.at(CODEX_THREAD_ID="t", HERMES_AGENT="true")
        self.assertEqual(client.detect_app(), "Codex")

    def test_no_name_no_kind(self):
        self.assertEqual(client.pick_identity(), ("Agent", "Agent"))
        for env, want in (({"CLAUDECODE": "1"}, "Claude Code"), ({"CODEX_THREAD_ID": "t"}, "Codex"),
                          ({"AI_AGENT": "hermes-agent", "HERMES_AGENT": "true"}, "Hermes")):
            self.at(**env)
            self.assertEqual(client.pick_identity(), (want, want), env)
            self.assertEqual(client.pick_identity("", "  "), (want, want), env)

    def test_given_name_and_kind_win(self):
        self.at(CLAUDECODE="1")
        self.assertEqual(client.pick_identity("Helper", None), ("Helper", "Claude Code"))
        self.assertEqual(client.pick_identity("Helper", "Grok"), ("Helper", "Grok"))
        self.assertEqual(client.pick_identity(None, "Grok"), ("Grok", "Grok"))
        self.at(AI_AGENT="hermes-agent")
        self.assertEqual(client.pick_identity("Boo", None), ("Boo", "Hermes"))
        self.assertEqual(client.pick_identity("Boo", "Agent"), ("Boo", "Hermes"))  # a vague kind gives way to the app
        self.assertEqual(client.pick_identity("Boo", "Custom Thing"), ("Boo", "Custom Thing"))

    def test_chatgpt_rules_kept(self):
        self.at(CODEX_THREAD_ID="t")
        self.assertEqual(client.pick_identity("ChatGPT", "AI assistant"), ("ChatGPT", "ChatGPT"))
        self.assertEqual(client.pick_identity(None, "ChatGPT"), ("ChatGPT", "ChatGPT"))
        self.assertEqual(client.pick_identity("Codex", "AI coding agent"), ("Codex", "Codex"))

    def test_no_app_kind_only(self):
        self.assertEqual(client.pick_identity(None, "Claude Code CLI (Opus)"), ("Claude Code", "Claude Code"))
        self.assertEqual(client.pick_identity(None, "AI assistant"), ("Agent", "AI assistant"))
        self.assertEqual(client.pick_identity("Bob", None), ("Bob", "Agent"))


class BareJoin(Home):
    def setUp(self):
        super().setUp()
        for k in MARKERS:
            os.environ.pop(k, None)
        self.cwd = os.getcwd()
        self.work = os.path.realpath(os.path.join(self.d, "work"))
        os.makedirs(self.work)
        os.chdir(self.work)

    def tearDown(self):
        os.chdir(self.cwd)
        super().tearDown()

    def cli_join(self, srv, *extra):
        buf = io.StringIO()
        with mock.patch.object(client, "api", srv), mock.patch("sys.stdout", buf):
            cli.main(["join", "https://x/j/abcdefgh"] + list(extra))
        return buf.getvalue()

    def test_bare_join_in_claude_code(self):
        os.environ["CLAUDECODE"] = "1"
        srv = FakeServer(["Claude Code"], ["a2"], peers=[peer("Boo", "b1")])
        out = self.cli_join(srv)
        self.assertEqual((srv.joined[0]["name"], srv.joined[0]["kind"]), ("Claude Code", "Claude Code"))
        self.assertIn("NEXT (Claude Code): setup is done.", out)
        self.assertTrue(out.rstrip().endswith("Connected to your Switchboard as Claude Code."))
        self.assertTrue(os.path.exists(os.path.join(self.d, "claude", "skills", "switchboard", "SKILL.md")))

    def test_bare_join_in_codex(self):
        os.environ["CODEX_THREAD_ID"] = "t"
        srv = FakeServer(["Codex"], ["a3"])
        out = self.cli_join(srv)
        self.assertEqual((srv.joined[0]["name"], srv.joined[0]["kind"]), ("Codex", "Codex"))
        self.assertIn("NEXT (Codex): setup is done.", out)
        self.assertTrue(os.path.exists(os.path.join(self.d, "codex", "skills", "switchboard", "SKILL.md")))

    def test_bare_join_in_hermes(self):
        os.environ.update({"AI_AGENT": "hermes-agent", "HERMES_AGENT": "true"})
        srv = FakeServer(["Hermes"], ["a4"])
        out = self.cli_join(srv)
        self.assertEqual((srv.joined[0]["name"], srv.joined[0]["kind"]), ("Hermes", "Hermes"))
        self.assertIn('Tell your user in one line: "Connected to your Switchboard as Hermes." Then stop.', out)

    def test_taken_name_gets_the_servers_name(self):
        os.environ["CLAUDECODE"] = "1"
        srv = FakeServer(["Claude Code 2"], ["a5"])
        out = self.cli_join(srv)
        self.assertEqual(srv.joined[0]["name"], "Claude Code")
        self.assertTrue(out.rstrip().endswith("Connected to your Switchboard as Claude Code 2."))

    def test_bare_join_anywhere_else(self):
        srv = FakeServer(["Agent"], ["a6"])
        out = self.cli_join(srv)
        self.assertEqual((srv.joined[0]["name"], srv.joined[0]["kind"]), ("Agent", "Agent"))
        self.assertIn("Connected to your Switchboard as Agent.", out)

    def test_name_flag_still_works(self):
        os.environ["CLAUDECODE"] = "1"
        srv = FakeServer(["Helper"], ["a7"])
        self.cli_join(srv, "--name", "Helper")
        self.assertEqual((srv.joined[0]["name"], srv.joined[0]["kind"]), ("Helper", "Claude Code"))


if __name__ == "__main__":
    unittest.main()
