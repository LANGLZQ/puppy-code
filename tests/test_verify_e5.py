import sys, tempfile, unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from codecore.verify_e5 import (doctor, impacted_tests, run_verification,
                                syntax_errors, verification_plan)

def _proj(d):
    root = Path(d)
    (root / "app.py").write_text("def greet():\n    return 'hi'\n", encoding="utf-8")
    (root / "AGENTS.md").write_text("# rules\n", encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_app.py").write_text(
        "import unittest\nfrom app import greet\n"
        "class T(unittest.TestCase):\n    def test_g(self): self.assertEqual(greet(), 'hi')\n",
        encoding="utf-8")
    return root

class TestVerifyE5(unittest.TestCase):
    def test_doctor_healthy(self):
        with tempfile.TemporaryDirectory() as d:
            r = doctor(_proj(d))
            self.assertTrue(r["healthy"]); self.assertEqual(r["test_count"], 1)
            self.assertIn("AGENTS.md", str(r["checks"]))
    def test_doctor_finds_syntax_and_secret_location_only(self):
        with tempfile.TemporaryDirectory() as d:
            root = _proj(d)
            (root / "bad.py").write_text("def broken(:\n", encoding="utf-8")
            (root / "cfg.py").write_text("api_key = 'abcdefgh12345678'\n", encoding="utf-8")
            r = doctor(root)
            self.assertFalse(r["healthy"])
            self.assertTrue(r["syntax_errors"]); self.assertTrue(r["secret_locations"])
            self.assertNotIn("abcdefgh", str(r))
    def test_syntax_errors(self):
        with tempfile.TemporaryDirectory() as d:
            root = _proj(d)
            self.assertEqual(syntax_errors(root), [])
    def test_impacted_tests(self):
        with tempfile.TemporaryDirectory() as d:
            root = _proj(d)
            r = impacted_tests(root, ["app.py"])
            self.assertIn("tests/test_app.py", r["tests"])
            self.assertTrue(r["approximate"])
    def test_impacted_fallback_all(self):
        with tempfile.TemporaryDirectory() as d:
            root = _proj(d)
            r = impacted_tests(root, ["unknown_xyz.py"])
            self.assertIn("tests/test_app.py", r["tests"])
    def test_plan_is_readonly_shape(self):
        with tempfile.TemporaryDirectory() as d:
            plan = verification_plan(_proj(d), ["app.py"])
            self.assertIn("unittest", " ".join(plan["commands"][0]))
    def test_run_requires_confirm(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(PermissionError):
                run_verification(_proj(d), confirmed=False)
    def test_run_verification_passes(self):
        with tempfile.TemporaryDirectory() as d:
            r = run_verification(_proj(d), ["app.py"], confirmed=True, timeout=60)
            self.assertTrue(r["ok"], r["feedback_for_model"])
            self.assertGreaterEqual(r["tests_ran"], 1)
    def test_run_verification_failure_feedback(self):
        with tempfile.TemporaryDirectory() as d:
            root = _proj(d)
            (root / "tests" / "test_app.py").write_text(
                "import unittest\nclass T(unittest.TestCase):\n"
                "    def test_x(self): self.assertEqual(1, 2)\n", encoding="utf-8")
            r = run_verification(root, ["app.py"], confirmed=True, timeout=60)
            self.assertFalse(r["ok"]); self.assertIn("修复", r["feedback_for_model"])

if __name__ == "__main__":
    unittest.main()
