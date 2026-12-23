import subprocess, tempfile, unittest
from pathlib import Path
from codecore.terminal import (TerminalAssistant, collect_context, format_context,
                               suggest_command)

class TestTerminalD(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
        (self.root / "AGENTS.md").write_text("跑测试用 unittest", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root)
        subprocess.run(["git", "config", "user.email", "t@t.t"], cwd=self.root)
        subprocess.run(["git", "config", "user.name", "t"], cwd=self.root)
        self.a = TerminalAssistant(self.root)
    def tearDown(self): self.tmp.cleanup()
    def test_context_git_tree_langs(self):
        ctx = collect_context(self.a.ws)
        self.assertTrue(ctx["is_git"]); self.assertGreaterEqual(ctx["dirty_count"], 1)
        self.assertIn("app.py", ctx["tree"]); self.assertIn("AGENTS.md", ctx["rules"])
        self.assertIn("git", format_context(ctx))
    def test_suggest_rules(self):
        self.assertIn("unittest", suggest_command("帮我跑测试")["command"])
        self.assertEqual(suggest_command("git 状态")["argv"][:2], ["git", "status"])
        self.assertIn("greet", suggest_command("搜索 greet")["command"])
        self.assertIsNone(suggest_command("今天天气怎么样"))
    def test_suggest_blocked_dangerous(self):
        for text in ("删除所有文件", "推送到远程 push", "pip install requests"):
            s = suggest_command(text)
            self.assertEqual(s["risk"], "blocked"); self.assertIsNone(s["command"])
    def test_natural_language_never_executes(self):
        reply = self.a.handle("跑测试")
        self.assertIn("未确认，未执行", reply)
    def test_run_requires_confirm_then_executes_whitelist(self):
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_x.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n def test_a(self): self.assertTrue(True)\n",
            encoding="utf-8")
        self.assertIn("未执行", self.a.handle("/run 跑测试", confirm=False))
        reply = self.a.handle("/run 跑测试", confirm=True)
        self.assertIn("退出码 0", reply)
    def test_blocked_not_executed_even_confirmed(self):
        reply = self.a.handle("/run 删除文件", confirm=True)
        self.assertIn("没有可执行命令", reply)
    def test_slash_help_context_search_plan(self):
        self.assertIn("/context", self.a.handle("/help"))
        self.assertIn("app.py", self.a.handle("/context"))
        self.assertIn("greet", self.a.handle("/search greet"))
        self.assertTrue(self.a.handle("/plan 加功能"))
        self.assertIn("未知斜杠命令", self.a.handle("/nope"))
    def test_mode_readonly_default_and_switch_needs_yes(self):
        self.assertEqual(self.a.mode, "readonly")
        self.assertIn("需确认", self.a.handle("/mode write"))
        self.assertEqual(self.a.mode, "readonly")
        self.a.handle("/mode write --yes"); self.assertEqual(self.a.mode, "write")
        self.a.handle("/mode readonly"); self.assertEqual(self.a.mode, "readonly")
    def test_history_persisted_and_searchable(self):
        self.a.handle("/help"); self.a.handle("git 状态")
        rows = self.a.history.load()
        self.assertGreaterEqual(len(rows), 3)
        self.assertTrue(self.a.history.search("git"))
        self.assertIn("user", self.a.handle("/history 5"))
    def test_exit_flag(self):
        self.a.handle("/exit"); self.assertTrue(self.a.should_exit)
    def test_write_suggestion_blocked_in_readonly(self):
        s = {"command": "git status", "reason": "x", "risk": "high", "write": True}
        self.assertIn("只读模式拒绝", self.a.execute_suggestion(s, confirm=True))
    def test_repl_with_fake_io(self):
        from codecore.terminal import run_repl
        inputs = iter(["/help", "/run git 状态", "n", "/exit"])
        out = []
        rc = run_repl(self.root, input_fn=lambda prompt="": next(inputs), print_fn=out.append)
        self.assertEqual(rc, 0); self.assertTrue(any("斜杠命令" in str(x) for x in out))

if __name__ == "__main__": unittest.main()
