import tempfile, unittest
from pathlib import Path
from codecore.core import NeedConfirm, Workspace

class TestV12(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(
            "def greet(name):\n    return 'hi ' + name\n", encoding="utf-8")
        (self.root / "main.py").write_text(
            "from app import greet\nprint(greet('a'))\nprint(greet('b'))\n",
            encoding="utf-8")
        self.ws = Workspace(self.root)
    def tearDown(self): self.tmp.cleanup()

    def test_project_rules_read_and_plan(self):
        (self.root / "AGENTS.md").write_text(
            "# 规则\n测试命令：python -m unittest\n不要改生成文件。", encoding="utf-8")
        rules = self.ws.project_rules()
        self.assertEqual([r["path"] for r in rules], ["AGENTS.md"])
        self.assertIn("unittest", self.ws.rules_text())
        self.assertIn("AGENTS.md", self.ws.plan("改 greet"))

    def test_repo_map_ranks_referenced_and_budget(self):
        m = self.ws.repo_map(4000)
        self.assertIn("app.py", m); self.assertIn("greet", m)
        # app.py 被 main 引用，排在 main.py 前
        self.assertLess(m.index("app.py"), m.index("main.py"))
        small = self.ws.repo_map(120)
        self.assertLessEqual(len(small), 220)

    def test_apply_batch_and_undo_batch(self):
        (self.root / "b.py").write_text("x = 1\n", encoding="utf-8")
        p1 = self.ws.propose_replace("app.py", "hi ", "hello ")
        p2 = self.ws.propose_replace("b.py", "x = 1", "x = 2")
        with self.assertRaises(NeedConfirm):
            self.ws.apply_batch([p1.id, p2.id])
        chosen = self.ws.apply_batch([p1.id, p2.id], confirmed=True)
        self.assertEqual(len(chosen), 2)
        self.assertIn("hello ", (self.root / "app.py").read_text(encoding="utf-8"))
        self.assertIn("x = 2", (self.root / "b.py").read_text(encoding="utf-8"))
        self.ws.undo_last(confirmed=True)
        self.assertIn("hi ", (self.root / "app.py").read_text(encoding="utf-8"))
        self.assertIn("x = 1", (self.root / "b.py").read_text(encoding="utf-8"))

    def test_apply_batch_atomic_reject_on_stale(self):
        (self.root / "b.py").write_text("x = 1\n", encoding="utf-8")
        p1 = self.ws.propose_replace("app.py", "hi ", "hello ")
        p2 = self.ws.propose_replace("b.py", "x = 1", "x = 2")
        (self.root / "b.py").write_text("x = 99\n", encoding="utf-8")  # 提案后被改
        with self.assertRaises(ValueError):
            self.ws.apply_batch([p1.id, p2.id], confirmed=True)
        # 整批拒绝：app.py 也没被写
        self.assertIn("hi ", (self.root / "app.py").read_text(encoding="utf-8"))

    def test_apply_batch_same_path_rejected(self):
        p1 = self.ws.propose_replace("app.py", "hi ", "hello ")
        p2 = self.ws.propose_replace("app.py", "greet", "welcome")
        with self.assertRaises(ValueError):
            self.ws.apply_batch([p1.id, p2.id], confirmed=True)

if __name__ == "__main__":
    unittest.main()
