"""v1.3 测试：harness（会话/工具/端点/准则）+ minimal 极简审查。"""
import json, os, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from codecore.core import Workspace, NeedConfirm, SandboxError
from codecore.harness import (GUIDELINES, EndpointBook, SessionStore,
                              ToolHarness, classify_command,
                              estimate_tokens, guideline_prompt)
from codecore.minimal import analyze_workspace, format_report
from codecore.cli import main as cli_main


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(
            "def greet(name):\n    return 'hello ' + name\n", encoding="utf-8")
        self.ws = Workspace(self.root)
        self.home = tempfile.TemporaryDirectory()
        self._old = os.environ.get("PUPPY_CODE_HOME")
        os.environ["PUPPY_CODE_HOME"] = self.home.name
        self.ws.config.base_url = self.ws.config.model = ""

    def tearDown(self):
        if self._old is None:
            os.environ.pop("PUPPY_CODE_HOME", None)
        else:
            os.environ["PUPPY_CODE_HOME"] = self._old
        self.tmp.cleanup(); self.home.cleanup()


class TestTokensGuidelines(Base):
    def test_estimate_tokens(self):
        self.assertEqual(estimate_tokens(""), 0)
        self.assertGreater(estimate_tokens("你好世界这是一个测试"), 3)
        self.assertGreater(estimate_tokens("x" * 400), 90)

    def test_guidelines(self):
        self.assertIn("极简阶梯", GUIDELINES)
        self.assertIn("简洁优先", guideline_prompt(["简洁优先"]))
        with self.assertRaises(ValueError):
            guideline_prompt(["不存在的准则"])


class TestSessions(Base):
    def test_create_list_context_manifest(self):
        store = SessionStore(self.ws)
        s = store.create("改 greet", ["app.py"], ["简洁优先", "极简阶梯"])
        self.assertEqual([x.id for x in store.list()], [s.id])
        m = store.context_manifest(s.id)
        self.assertTrue(m["files"][0]["exists"])
        self.assertGreater(m["total_tokens_est"], 0)
        self.assertIn("估算", m["note"])

    def test_context_traversal_rejected(self):
        store = SessionStore(self.ws)
        with self.assertRaises(SandboxError):
            store.create("坏", ["../outside.py"])
        s = store.create("好")
        with self.assertRaises(SandboxError):
            store.add_context(s.id, "/etc/passwd")

    def test_export_import_roundtrip_no_secret(self):
        store = SessionStore(self.ws)
        s = store.create("会话A", ["app.py"], ["外科手术"])
        store.add_message(s.id, "user", "greet 怎么改")
        text = store.export(s.id)
        self.assertNotIn("api_key", text)
        s2, dropped = store.import_session(text)
        self.assertNotEqual(s2.id, s.id)  # id 冲突换新
        self.assertEqual(s2.messages[0]["content"], "greet 怎么改")
        self.assertEqual(dropped, [])

    def test_import_drops_traversal_context(self):
        store = SessionStore(self.ws)
        evil = json.dumps({"session": {"id": "x1", "title": "坏导入",
                                       "context_files": ["../secret.txt", "app.py"],
                                       "api_key": "sk-should-not-survive"}})
        s, dropped = store.import_session(evil)
        self.assertEqual(dropped, ["../secret.txt"])
        self.assertEqual(s.context_files, ["app.py"])
        self.assertNotIn("sk-should", store.export(s.id))

    def test_delete_needs_confirm(self):
        store = SessionStore(self.ws)
        s = store.create("待删")
        with self.assertRaises(NeedConfirm):
            store.delete(s.id)
        store.delete(s.id, confirmed=True)
        self.assertEqual(store.list(), [])

    def test_ask_offline_records_messages(self):
        store = SessionStore(self.ws)
        s = store.create("离线问", ["app.py"])
        text, is_model = store.ask(s.id, "greet 在哪")
        self.assertFalse(is_model)
        self.assertIn("未配置模型端点", text)
        roles = [m["role"] for m in store.get(s.id).messages]
        self.assertEqual(roles, ["user", "assistant"])

    def test_build_messages_injects_guidelines(self):
        store = SessionStore(self.ws)
        s = store.create("准则注入", ["app.py"], ["极简阶梯"])
        msgs = store.build_messages(s.id, "问题")
        self.assertIn("极简阶梯", msgs[0]["content"])
        self.assertTrue(any("app.py" in m["content"] for m in msgs))


class TestToolHarness(Base):
    def test_read_tools_and_log(self):
        h = ToolHarness(self.ws, "sess1")
        out = h.execute("search", {"query": "greet"})
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"][0]["path"], "app.py")
        log = h.tool_log()
        self.assertEqual(log[-1]["tool"], "search")
        self.assertEqual(log[-1]["session"], "sess1")

    def test_propose_does_not_write(self):
        h = ToolHarness(self.ws)
        out = h.execute("propose_replace",
                        {"path": "app.py", "search": "hello", "replace": "你好"})
        self.assertIn("proposal_id", out["result"])
        self.assertIn("hello", (self.root / "app.py").read_text(encoding="utf-8"))

    def test_command_needs_confirm_and_whitelist(self):
        h = ToolHarness(self.ws)
        with self.assertRaises(NeedConfirm):
            h.execute("run_command", {"command": "echo hi"})
        out = h.execute("run_command", {"command": "echo hi"}, confirmed=True)
        self.assertEqual(out["result"]["code"], 0)
        with self.assertRaises(SandboxError):
            h.execute("run_command", {"command": "curl http://x"}, confirmed=True)

    def test_dangerous_command_rejected_and_logged(self):
        h = ToolHarness(self.ws)
        for cmd in ("rm -rf .", "git push", "python -c pass", "sudo ls"):
            with self.assertRaises(SandboxError, msg=cmd):
                h.execute("run_command", {"command": cmd}, confirmed=True)
        denied = [r for r in h.tool_log() if "denied" in r["status"]]
        self.assertGreaterEqual(len(denied), 4)

    def test_traversal_and_unknown_tool(self):
        h = ToolHarness(self.ws)
        with self.assertRaises(SandboxError):
            h.execute("read_file", {"path": "../outside.txt"})
        with self.assertRaises(KeyError):
            h.execute("no_such_tool", {})

    def test_classify(self):
        self.assertEqual(classify_command("git status")[0], "safe")
        self.assertEqual(classify_command("python -m unittest")[0], "confirm")
        self.assertEqual(classify_command("rm a.txt")[0], "dangerous")


class TestEndpoints(Base):
    def test_add_list_mask_use_remove(self):
        book = EndpointBook(Path(self.home.name) / "endpoints.json")
        book.add("本地", "http://localhost:11434/v1", "qwen", "sk-123456789")
        rows = book.list()
        self.assertNotIn("123456789", rows[0]["api_key"])
        cfg = book.use("本地")
        self.assertEqual(cfg.model, "qwen")
        from codecore.core import load_config
        self.assertEqual(load_config().model, "qwen")  # 已同步单端点配置
        with self.assertRaises(NeedConfirm):
            book.remove("本地")
        book.remove("本地", confirmed=True)
        self.assertEqual(book.list(), [])

    def test_add_validates(self):
        book = EndpointBook(Path(self.home.name) / "e.json")
        with self.assertRaises(ValueError):
            book.add("x", "ftp://bad", "m")
        with self.assertRaises(ValueError):
            book.add("x", "http://ok/v1", "")

    def test_test_endpoint_real_http_and_honest_failure(self):
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps({"data": [{"id": "m1"}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers(); self.wfile.write(body)
            def log_message(self, *a):
                pass
        srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            book = EndpointBook(Path(self.home.name) / "e.json")
            book.add("假端点", f"http://127.0.0.1:{srv.server_port}/v1", "m1")
            r = book.test("假端点")
            self.assertEqual(r["models"], ["m1"])
            self.assertTrue(r["model_available"])
            book.add("死的", "http://127.0.0.1:1/v1", "m1")
            with self.assertRaises(ConnectionError):
                book.test("死的", timeout=2)
        finally:
            srv.shutdown()


class TestMinimal(Base):
    def _write(self, name, text):
        (self.root / name).write_text(text, encoding="utf-8")
        self.ws._index = None

    def test_detects_complexity_and_abstraction(self):
        body = "\n".join(f"    x{i} = {i}" for i in range(70))
        self._write("big.py",
                    f"import os\n\ndef huge(a,b,c,d,e,f,g):\n{body}\n    return a\n\n"
                    "class OnlyOne:\n    def run(self):\n        return 1\n\n"
                    "def wrapper(x):\n    return greet(x)\n\n"
                    "def swallow():\n    try:\n        pass\n    except:\n        pass\n")
        r = analyze_workspace(self.ws)
        kinds = {f["kind"] for f in r["findings"]}
        for k in ("long-function", "many-params", "unused-import",
                  "single-method-class", "thin-wrapper", "bare-except"):
            self.assertIn(k, kinds, k)
        self.assertLess(r["score"], 100)
        self.assertIn("优先精简行动", format_report(r))

    def test_detects_duplicates_and_unused(self):
        block = "\n".join(f"value_{i} = compute_something({i})" for i in range(6))
        self._write("a.py", block + "\n\ndef never_called_xyz():\n    return 1\n")
        self._write("b.py", block + "\n")
        r = analyze_workspace(self.ws)
        kinds = {f["kind"] for f in r["findings"]}
        self.assertIn("duplicate-block", kinds)
        self.assertIn("maybe-unused", kinds)

    def test_clean_code_scores_high(self):
        r = analyze_workspace(self.ws)
        self.assertGreaterEqual(r["score"], 90)

    def test_paths_sandbox(self):
        with self.assertRaises(SandboxError):
            analyze_workspace(self.ws, ["../x.py"])


class TestCLI(Base):
    def test_cli_session_minimal_guidelines_tools(self):
        import io, contextlib
        def run(*argv):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                code = cli_main(["--root", str(self.root), *argv])
            return code, buf.getvalue()
        code, out = run("session-new", "CLI会话", "--file", "app.py",
                        "--guidelines", "简洁优先,极简阶梯")
        self.assertEqual(code, 0, out)
        sid = out.split()[1]
        code, out = run("session-list")
        self.assertIn("CLI会话", out)
        code, out = run("session-show", sid)
        self.assertIn("token 估算", out)
        code, out = run("minimal")
        self.assertIn("极简审查报告", out)
        code, out = run("guidelines")
        self.assertIn("极简阶梯", out)
        code, out = run("tools")
        self.assertIn("run_command", out)
        code, out = run("tool", "search", "--args", '{"query": "greet"}')
        self.assertIn("app.py", out)
        code, _ = run("tool", "run_command",
                      "--args", '{"command": "echo hi"}')
        self.assertEqual(code, 1)  # 无 --yes 拒绝
        code, out = run("endpoint", "list")
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
