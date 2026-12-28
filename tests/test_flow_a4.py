"""助手四本轮独立测试：handoff/context-pack/spec/rewind（只读与提案制）。"""
import io
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("PUPPY_CODE_HOME", tempfile.mkdtemp(prefix="puppy-a4-home-"))

from codecore.cli import main
from codecore.core import Workspace
from codecore.flow_a4 import context_pack, estimate_tokens, handoff, rewind_preview, spec_scaffold


class FlowA4Test(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(
            "def greet(name):\n    return 'hello ' + name\n", encoding="utf-8")
        (self.root / "test_app.py").write_text(
            "import unittest\nclass T(unittest.TestCase):\n    def test_greet(self): pass\n",
            encoding="utf-8")
        (self.root / ".env").write_text("SECRET=greet-token-should-not-leak\n", encoding="utf-8")
        (self.root / "AGENTS.md").write_text("跑测试: python -m unittest\n", encoding="utf-8")
        self.ws = Workspace(str(self.root))

    def tearDown(self):
        self.tmp.cleanup()

    def cli(self, *args):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main(["--root", str(self.root), *args])
        return code, buf.getvalue()

    def test_handoff_readonly_and_honest_no_git(self):
        before = sorted(p.name for p in self.root.iterdir())
        out = handoff(self.ws)
        self.assertIn("交接报告", out)
        self.assertIn("下一步清单", out)
        self.assertTrue("不是 git 仓库" in out or "git 分支" in out)
        after = sorted(p.name for p in self.root.iterdir() if p.name != ".puppy-code")
        self.assertEqual([x for x in before if x != ".puppy-code"], after)

    def test_handoff_lists_pending_proposal(self):
        prop = self.ws.propose_replace("app.py", "hello", "你好", "问候")
        self.assertIn(prop.id, handoff(self.ws))

    def test_context_pack_budget_and_no_secret(self):
        out = context_pack(self.ws, "greet", budget=800)
        self.assertIn("app.py", out)
        self.assertIn("token 估算", out)
        self.assertNotIn("should-not-leak", out)
        self.assertNotIn(".env", out.split("打包清单")[0].replace("AGENTS.md", ""))

    def test_context_pack_no_hit_honest(self):
        self.assertIn("无命中文件", context_pack(self.ws, "zzzznope", budget=1000))

    def test_spec_scaffold_checklist(self):
        out = spec_scaffold(self.ws, "给 greet 加参数校验")
        self.assertIn("验收清单", out)
        self.assertIn("- [ ]", out)
        self.assertIn("app.py", out)
        self.assertIn("只建议不自动跑", out)

    def test_spec_propose_does_not_write(self):
        code, out = self.cli("spec", "给 greet 加校验", "--propose")
        self.assertEqual(code, 0)
        self.assertIn("未写入", out)
        self.assertFalse((self.root / "SPEC-puppy.md").exists())

    def test_rewind_preview_no_checkpoint(self):
        self.assertIn("暂无检查点", rewind_preview(self.ws))

    def test_rewind_preview_shows_diff_without_writing(self):
        prop = self.ws.propose_replace("app.py", "hello", "你好")
        self.ws.apply_proposal(prop.id, confirmed=True)
        out = rewind_preview(self.ws)
        self.assertIn("回滚预览", out)
        self.assertIn("app.py", out)
        self.assertIn("你好", (self.root / "app.py").read_text(encoding="utf-8"))
        # 预览后 undo 仍可真回滚
        self.ws.undo_last(confirmed=True)
        self.assertIn("hello", (self.root / "app.py").read_text(encoding="utf-8"))

    def test_cli_all_four(self):
        for args in (("handoff",), ("context-pack", "greet"), ("spec", "改 greet"), ("rewind",)):
            code, out = self.cli(*args)
            self.assertEqual(code, 0, args)
            self.assertTrue(out.strip(), args)

    def test_estimate_tokens_cjk(self):
        self.assertGreater(estimate_tokens("你好世界"), estimate_tokens("abcd"))


if __name__ == "__main__":
    unittest.main()
