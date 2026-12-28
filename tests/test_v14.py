"""v1.4：影响面/doctor/密钥扫描/忽略规则/敏感文件防护 + 细节修复。"""
import io, os, sys, tempfile, unittest
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("PUPPY_CODE_HOME", tempfile.mkdtemp())
from codecore import Workspace, is_sensitive_path
from codecore.cli import main
from codecore.harness import SessionStore, ToolHarness
from codecore.insight import doctor, format_doctor, format_impact, impact, scan_secrets


class V14Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(
            "def greet(name):\n    return 'hi ' + name\n", encoding="utf-8")
        (self.root / "main.py").write_text(
            "from app import greet\n\ndef run():\n    return greet('x')\n",
            encoding="utf-8")
        (self.root / "cli.py").write_text(
            "from main import run\nprint(run())\n", encoding="utf-8")
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_app.py").write_text(
            "from app import greet\ndef test_greet():\n    assert greet('a')\n",
            encoding="utf-8")
        self.ws = Workspace(str(self.root))

    def tearDown(self):
        self.tmp.cleanup()


class TestImpact(V14Base):
    def test_symbol_direct_indirect_tests(self):
        r = impact(self.ws, "greet")
        self.assertEqual(r["definitions"][0]["path"], "app.py")
        self.assertIn("main.py", r["direct_files"])
        self.assertIn("tests/test_app.py", r["test_files"])
        self.assertIn("cli.py", r["indirect_files"])  # 经 main.run 二跳
        self.assertIn(r["risk"], ("low", "medium", "high"))
        self.assertIn("文本引用近似", format_impact(r))

    def test_file_target_imports(self):
        r = impact(self.ws, "app.py")
        self.assertEqual(r["kind"], "file")
        self.assertIn("greet", r["symbols"])
        self.assertTrue(r["import_refs"])

    def test_bad_target(self):
        with self.assertRaises(ValueError):
            impact(self.ws, "不存在.py")
        with self.assertRaises(ValueError):
            impact(self.ws, "  ")


class TestIgnoreAndSensitive(V14Base):
    def test_gitignore_and_puppyignore_respected(self):
        (self.root / "generated").mkdir()
        (self.root / "generated" / "big.py").write_text("x=1\n", encoding="utf-8")
        (self.root / "notes.tmp.py").write_text("y=2\n", encoding="utf-8")
        (self.root / ".gitignore").write_text(
            "generated/\n*.tmp.py\n!keep.tmp.py\n", encoding="utf-8")
        (self.root / "keep.tmp.py").write_text("z=3\n", encoding="utf-8")
        paths = [f.path for f in self.ws.index(refresh=True)]
        self.assertNotIn("generated/big.py", paths)
        self.assertNotIn("notes.tmp.py", paths)
        self.assertIn("keep.tmp.py", paths)  # ! 取反生效
        self.assertTrue(self.ws.is_ignored(".env") is False)

    def test_sensitive_not_indexed_or_context(self):
        (self.root / "credentials.json").write_text('{"k":1}', encoding="utf-8")
        (self.root / ".env").write_text("KEY=abc\n", encoding="utf-8")
        paths = [f.path for f in self.ws.index(refresh=True)]
        self.assertNotIn("credentials.json", paths)
        self.assertTrue(is_sensitive_path(".env.local"))
        self.assertTrue(is_sensitive_path("a/id_rsa"))
        self.assertFalse(is_sensitive_path("app.py"))
        with self.assertRaises(ValueError):
            SessionStore(self.ws).create("t", [".env"])
        with self.assertRaises(Exception):
            ToolHarness(self.ws).execute("read_file", {"path": ".env"})


class TestSecretsDoctor(V14Base):
    def test_secret_scan_masked(self):
        secret = "sk-" + "A" * 24
        (self.root / "cfg.py").write_text(
            f'API_KEY = "{secret}"\nEXAMPLE = "your-api-key-here"\n',
            encoding="utf-8")
        (self.root / ".env").write_text("X=1\n", encoding="utf-8")
        self.ws.index(refresh=True)
        findings = scan_secrets(self.ws)
        text = str(findings)
        self.assertNotIn(secret, text)  # 完整密钥绝不进报告
        self.assertTrue(any(f["path"] == "cfg.py" for f in findings))
        self.assertTrue(any(f["path"] == ".env" and f["level"] == "高风险"
                            for f in findings))  # .env 未被忽略覆盖

    def test_doctor_checks_and_fix_hints(self):
        (self.root / ".gitignore").write_text(".puppy-code/\n.env\n",
                                              encoding="utf-8")
        (self.root / "AGENTS.md").write_text("测试: unittest\n", encoding="utf-8")
        r = doctor(self.ws)
        names = [c["name"] for c in r["checks"]]
        self.assertIn("密钥扫描", names)
        self.assertEqual(r["summary"]["fail"], 0)
        self.assertIn("doctor 只读", format_doctor(r))

    def test_doctor_stale_proposal(self):
        p = self.ws.propose_replace("app.py", "hi", "hello")
        (self.root / "app.py").write_text("changed\n", encoding="utf-8")
        r = doctor(self.ws)
        stale = [c for c in r["checks"] if c["name"] == "待确认提案"][0]
        self.assertEqual(stale["status"], "warn")
        self.assertIn(p.id, stale["detail"])


class TestDetailFixes(V14Base):
    def test_bad_regex_friendly(self):
        with self.assertRaises(ValueError):
            self.ws.search("[unclosed", regex=True)

    def test_noop_proposal_rejected(self):
        with self.assertRaises(ValueError):
            self.ws.propose_replace("app.py", "hi", "hi")
        with self.assertRaises(ValueError):
            self.ws.propose_write("app.py",
                                  (self.root / "app.py").read_text(encoding="utf-8"))

    def test_pip_blocked(self):
        with self.assertRaises(Exception):
            self.ws.check_command("python -m pip install requests")
        self.ws.check_command("python -m unittest")  # 正常测试命令仍可

    def test_empty_file_lines_zero(self):
        (self.root / "empty.py").write_text("", encoding="utf-8")
        f = [x for x in self.ws.index(refresh=True) if x.path == "empty.py"][0]
        self.assertEqual(f.lines, 0)


class TestCliV14(V14Base):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--root", str(self.root), *argv])
        return code, out.getvalue() + err.getvalue()

    def test_cli_impact_doctor_secrets(self):
        code, out = self.run_cli("impact", "greet")
        self.assertEqual(code, 0); self.assertIn("影响面", out)
        code, out = self.run_cli("doctor")
        self.assertIn("健康检查", out)
        code, out = self.run_cli("secrets")
        self.assertEqual(code, 0); self.assertIn("密钥扫描", out)


if __name__ == "__main__":
    unittest.main()
