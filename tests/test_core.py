import json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from codecore.core import Workspace, LLMConfig, NeedConfirm, SandboxError, save_config, load_config
from codecore.cli import main as cli_main


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(
            "def greet(name):\n    return 'hello ' + name\n\nclass Dog:\n    pass\n", encoding="utf-8")
        (self.root / "util.js").write_text("function add(a,b){return a+b}\n", encoding="utf-8")
        (self.root / "node_modules").mkdir()
        (self.root / "node_modules" / "x.js").write_text("function hidden(){}\n", encoding="utf-8")
        os.environ["PUPPY_CODE_HOME"] = str(self.root / "cfghome")
        self.ws = Workspace(self.root)
        self.ws.config = LLMConfig()  # 默认离线

    def tearDown(self):
        self.tmp.cleanup()


class TestIndexSearch(Base):
    def test_index_ignores_node_modules(self):
        paths = [f.path for f in self.ws.index()]
        self.assertIn("app.py", paths); self.assertNotIn("node_modules/x.js", paths)

    def test_symbols(self):
        self.assertIn(("app.py", "greet"), self.ws.search_symbol("gree"))
        self.assertIn(("app.py", "Dog"), self.ws.search_symbol("dog"))

    def test_search_and_regex(self):
        self.assertEqual(self.ws.search("hello")[0].path, "app.py")
        self.assertTrue(self.ws.search(r"def \w+", regex=True))
        self.assertEqual(self.ws.search("不存在的东西xyz"), [])

    def test_tree_and_explain(self):
        self.assertIn("app.py", self.ws.tree())
        self.assertIn("离线规则分析", self.ws.explain())

    def test_read_file_lines(self):
        self.assertIn("def greet", self.ws.read_file("app.py", 1, 1))


class TestSandbox(Base):
    def test_traversal_rejected(self):
        with self.assertRaises(SandboxError):
            self.ws.resolve("../outside.txt")
        with self.assertRaises(SandboxError):
            self.ws.read_file("../../etc/passwd")

    def test_absolute_outside_rejected(self):
        with self.assertRaises(SandboxError):
            self.ws.propose_write("/tmp/evil.py", "x")

    def test_symlink_escape_rejected(self):
        link = self.root / "link.txt"
        try:
            link.symlink_to("/etc/passwd")
        except OSError:
            self.skipTest("无法建符号链接")
        with self.assertRaises(SandboxError):
            self.ws.read_file("link.txt")


class TestProposals(Base):
    def test_propose_diff_not_written_until_confirm(self):
        p = self.ws.propose_replace("app.py", "hello", "你好", "打招呼改中文")
        self.assertIn("-    return 'hello ' + name", p.diff)
        self.assertIn("+    return '你好 ' + name", p.diff)
        self.assertIn("hello", (self.root / "app.py").read_text())  # 未写入
        with self.assertRaises(NeedConfirm):
            self.ws.apply_proposal(p.id)  # 无确认拒绝
        self.ws.apply_proposal(p.id, confirmed=True)
        self.assertIn("你好", (self.root / "app.py").read_text())

    def test_replace_must_exist_and_unique(self):
        with self.assertRaises(ValueError):
            self.ws.propose_replace("app.py", "不存在", "x")
        (self.root / "dup.py").write_text("a=1\na=1\n")
        with self.assertRaises(ValueError):
            self.ws.propose_replace("dup.py", "a=1", "a=2")

    def test_stale_proposal_rejected(self):
        p = self.ws.propose_replace("app.py", "hello", "hi")
        (self.root / "app.py").write_text("changed\n")
        with self.assertRaises(ValueError):
            self.ws.apply_proposal(p.id, confirmed=True)

    def test_new_file_and_undo(self):
        p = self.ws.propose_write("new.py", "print(1)\n")
        self.ws.apply_proposal(p.id, confirmed=True)
        self.assertTrue((self.root / "new.py").exists())
        with self.assertRaises(NeedConfirm):
            self.ws.undo_last()
        self.ws.undo_last(confirmed=True)
        self.assertFalse((self.root / "new.py").exists())

    def test_undo_restores_content(self):
        p = self.ws.propose_replace("app.py", "hello", "hi")
        self.ws.apply_proposal(p.id, confirmed=True)
        self.ws.undo_last(confirmed=True)
        self.assertIn("hello", (self.root / "app.py").read_text())

    def test_reject(self):
        p = self.ws.propose_replace("app.py", "hello", "hi")
        self.ws.reject_proposal(p.id)
        with self.assertRaises(ValueError):
            self.ws.apply_proposal(p.id, confirmed=True)

    def test_parse_edit_blocks(self):
        text = "FILE: app.py\n<<<<<<< SEARCH\n    return 'hello ' + name\n=======\n    return 'hi ' + name\n>>>>>>> REPLACE"
        props = self.ws.parse_edit_blocks(text)
        self.assertEqual(len(props), 1)
        self.assertIn("hello", (self.root / "app.py").read_text())  # 只提案不写


class TestCommands(Base):
    def test_whitelist_and_confirm(self):
        with self.assertRaises(NeedConfirm):
            self.ws.run_command("echo hi")
        r = self.ws.run_command("echo hi", confirmed=True)
        self.assertEqual(r["code"], 0); self.assertIn("hi", r["stdout"])

    def test_dangerous_rejected(self):
        for cmd in ["rm -rf .", "echo hi; rm x", "echo $(whoami)", "git push",
                    "python -c 'import os'", "curl http://x"]:
            with self.assertRaises(SandboxError, msg=cmd):
                self.ws.check_command(cmd)

    def test_git_readonly_allowed(self):
        self.assertEqual(self.ws.check_command("git status")[0], "git")

    def test_timeout(self):
        (self.root / "slow.py").write_text("import time; time.sleep(5)\n")
        r = self.ws.run_command(f"{sys.executable} slow.py", confirmed=True, timeout=1)
        self.assertTrue(r["timeout"])


class TestAskAndConfig(Base):
    def test_offline_honest(self):
        text, is_model = self.ws.ask("greet 函数在哪")
        self.assertFalse(is_model)
        self.assertIn("未配置模型端点", text)
        self.assertIn("app.py", text)

    def test_plan_readonly(self):
        before = (self.root / "app.py").read_text()
        self.assertIn("只读", self.ws.plan("改 greet 的问候语"))
        self.assertEqual(before, (self.root / "app.py").read_text())

    def test_config_roundtrip_masked(self):
        save_config(LLMConfig("http://localhost:11434/v1", "qwen", "sk-secret123"))
        c = load_config()
        self.assertTrue(c.configured)
        self.assertNotIn("secret", c.masked())

    def test_model_endpoint_openai_compatible(self):
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                assert body["model"] == "fake"
                reply = ("改好了：\nFILE: app.py\n<<<<<<< SEARCH\n    return 'hello ' + name\n"
                         "=======\n    return 'hi ' + name\n>>>>>>> REPLACE")
                data = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data))); self.end_headers()
                self.wfile.write(data)
            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            self.ws.config = LLMConfig(f"http://127.0.0.1:{srv.server_port}/v1", "fake")
            text, is_model = self.ws.ask("把 hello 改成 hi")
            self.assertTrue(is_model)
            self.assertIn("已生成编辑提案", text)
            self.assertIn("hello", (self.root / "app.py").read_text())  # 模型也不能直接写
        finally:
            srv.shutdown()

    def test_unreachable_endpoint_clear_error(self):
        self.ws.config = LLMConfig("http://127.0.0.1:9/v1", "fake")
        with self.assertRaises(ConnectionError):
            self.ws.ask("hi")


class TestSessionAndCli(Base):
    def test_history_recorded_no_key(self):
        self.ws.index(); self.ws.plan("x")
        kinds = [r["kind"] for r in self.ws.history()]
        self.assertIn("index", kinds); self.assertIn("plan", kinds)

    def test_cli_end_to_end(self):
        self.assertEqual(cli_main(["--root", str(self.root), "search", "hello"]), 0)
        self.assertEqual(cli_main(["--root", str(self.root), "propose-replace",
                                   "app.py", "hello", "你好"]), 0)
        pid = self.ws.proposals()[-1].id
        # 无 --yes 且非 tty：拒绝，文件不变
        self.assertEqual(cli_main(["--root", str(self.root), "apply", pid]), 2)
        self.assertIn("hello", (self.root / "app.py").read_text())
        self.assertEqual(cli_main(["--root", str(self.root), "apply", pid, "--yes"]), 0)
        self.assertIn("你好", (self.root / "app.py").read_text())
        self.assertEqual(cli_main(["--root", str(self.root), "run", "--yes", "--", "echo", "ok"]), 0)
        self.assertEqual(cli_main(["--root", str(self.root), "run", "echo", "no"]), 2)


if __name__ == "__main__":
    unittest.main()
