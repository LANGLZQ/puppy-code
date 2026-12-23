import json, os, sys, tempfile, threading, time, unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from codecore.core import Workspace, LLMConfig, Proposal
from codecore.team import Team, TeamTask, topo_layers, review_proposal, format_run, ROLES
from codecore.cli import main as cli_main


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "app.py").write_text(
            "def greet(name):\n    return 'hello ' + name\n", encoding="utf-8")
        (self.root / "util.py").write_text(
            "def greet_all(names):\n    return [greet(n) for n in names]\n", encoding="utf-8")
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_app.py").write_text(
            "def test_greet():\n    assert True\n", encoding="utf-8")
        os.environ["PUPPY_CODE_HOME"] = str(self.root / "cfghome")
        self.ws = Workspace(self.root)
        self.ws.config = LLMConfig()  # 离线
        self.team = Team(self.ws)

    def tearDown(self):
        self.tmp.cleanup()


class TestPlan(Base):
    def test_offline_plan_roles_deps_readonly_flags(self):
        run = self.team.plan("给 greet 加参数校验")
        self.assertEqual(run.mode, "offline")
        self.assertIn("非 AI", run.note)  # 诚实标注
        roles = {t.role for t in run.tasks}
        self.assertEqual(roles, {"planner", "executor", "reviewer", "tester"})
        for t in run.tasks:
            self.assertEqual(t.status, "todo")
            if t.role != "executor":
                self.assertTrue(t.readonly, t)
            else:
                self.assertFalse(t.readonly)
        prop = next(t for t in run.tasks if t.kind == "propose")
        self.assertTrue(prop.depends_on)  # 依赖只读摸底
        review = next(t for t in run.tasks if t.kind == "review")
        self.assertEqual(review.depends_on, [prop.id])
        layers = topo_layers(run.tasks)
        self.assertGreaterEqual(len(layers[0]), 2)  # 首层多个只读可并行
        self.assertIn("离线规则", format_run(run))

    def test_topo_cycle_and_unknown_dep(self):
        a = TeamTask("T1", "a", "planner", "search", True, ["T2"])
        b = TeamTask("T2", "b", "planner", "search", True, ["T1"])
        with self.assertRaises(ValueError):
            topo_layers([a, b])
        c = TeamTask("T1", "c", "planner", "search", True, ["T9"])
        with self.assertRaises(ValueError):
            topo_layers([c])

    def test_empty_goal_rejected(self):
        with self.assertRaises(ValueError):
            self.team.plan("  ")


class TestRun(Base):
    def test_parallel_readonly_true_concurrency(self):
        orig = self.ws.search
        def slow_search(q, **kw):
            time.sleep(0.25)
            return orig(q, **kw)
        self.ws.search = slow_search
        run = self.team.run("优化 greet 问候逻辑")
        self.assertGreaterEqual(run.max_concurrent, 2)  # 线程池真并行
        threads = {t.thread for t in run.tasks if t.readonly and t.kind == "search"}
        self.assertGreaterEqual(len(threads), 2)

    def test_offline_run_no_fake_proposal_no_write(self):
        before = (self.root / "app.py").read_text()
        run = self.team.run("给 greet 加参数校验")
        self.assertEqual(run.status, "done")
        prop = next(t for t in run.tasks if t.kind == "propose")
        self.assertEqual(prop.proposal_ids, [])
        self.assertIn("离线模式无法", prop.result)  # 不假装 AI 写代码
        self.assertEqual((self.root / "app.py").read_text(), before)
        tester = next(t for t in run.tasks if t.kind == "test-plan")
        self.assertIn("test_app.py", tester.result)
        self.assertIn("不自动运行", tester.result)

    def test_explicit_replace_proposal_awaiting_confirm_then_sync(self):
        run = self.team.run("把 hello 改成你好",
                            replace_spec=("app.py", "hello", "你好"))
        self.assertEqual(run.status, "awaiting_confirm")
        prop_task = next(t for t in run.tasks if t.kind == "propose")
        self.assertEqual(prop_task.status, "awaiting_confirm")
        self.assertEqual(len(prop_task.proposal_ids), 1)
        # 绝不自动落盘
        self.assertIn("hello", (self.root / "app.py").read_text())
        review = next(t for t in run.tasks if t.kind == "review")
        self.assertEqual(review.status, "done")
        self.assertIn("风险=low", review.result)
        # 用户确认应用后状态同步 待确认→完成
        self.ws.apply_proposal(prop_task.proposal_ids[0], confirmed=True)
        run2 = self.team.get_run(run.id)
        self.assertEqual(run2.status, "done")
        self.assertIn("你好", (self.root / "app.py").read_text())

    def test_rejected_proposal_syncs_failed(self):
        run = self.team.run("改问候", replace_spec=("app.py", "hello", "hi"))
        pid = next(t for t in run.tasks if t.kind == "propose").proposal_ids[0]
        self.ws.reject_proposal(pid)
        self.assertEqual(self.team.get_run(run.id).status, "failed")

    def test_export_json_and_sandbox(self):
        run = self.team.run("给 greet 加校验")
        text = self.team.export_json(run.id)
        d = json.loads(text)
        self.assertEqual(d["run"]["id"], run.id)
        self.assertTrue(all("status" in t and "role" in t for t in d["run"]["tasks"]))
        out = self.team.export_json(run.id, "team-record.json")
        self.assertTrue(Path(out).exists())
        with self.assertRaises(Exception):  # 沙箱防穿越
            self.team.export_json(run.id, "../evil.json")

    def test_persistence_list(self):
        r1 = self.team.plan("任务一 greet")
        self.assertIn(r1.id, [r.id for r in self.team.list_runs()])


class TestReview(Base):
    def test_secret_and_sensitive_path_high_risk(self):
        p = Proposal("x1", ".env", "", "API_KEY='sk-1234567890abcdefghij'\n")
        risk, findings = review_proposal(p)
        self.assertEqual(risk, "high")
        msgs = " ".join(f["msg"] for f in findings)
        self.assertIn("敏感路径", msgs)
        self.assertIn("密钥", msgs)

    def test_dangerous_code_and_big_change(self):
        p = Proposal("x2", "app.py", "a\n", "import os\nos.system('ls')\n" + "x=1\n" * 80)
        risk, findings = review_proposal(p)
        self.assertIn(risk, ("medium", "high"))
        msgs = " ".join(f["msg"] for f in findings)
        self.assertIn("shell", msgs)
        self.assertIn("超过 50 行", msgs)

    def test_clean_small_change_low(self):
        p = self.ws.propose_replace("app.py", "hello", "hi")
        risk, findings = review_proposal(p)
        self.assertEqual(risk, "low")


class FakeModel:
    """本地假 OpenAI 兼容端点：规划返回 JSON 拆解，执行返回 SEARCH/REPLACE。"""
    def __init__(self):
        outer = self
        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                prompt = body["messages"][-1]["content"]
                if "规划角色" in prompt:
                    reply = json.dumps([
                        {"title": "搜 greet", "role": "planner", "kind": "search",
                         "readonly": True, "depends_on": [], "detail": "greet"},
                        {"title": "生成提案", "role": "executor", "kind": "propose",
                         "readonly": False, "depends_on": [1], "detail": ""},
                        {"title": "审查", "role": "reviewer", "kind": "review",
                         "readonly": True, "depends_on": [2], "detail": ""},
                        {"title": "测试建议", "role": "tester", "kind": "test-plan",
                         "readonly": True, "depends_on": [3], "detail": ""}])
                else:
                    reply = ("FILE: app.py\n<<<<<<< SEARCH\n    return 'hello ' + name\n"
                             "=======\n    return 'hi ' + name\n>>>>>>> REPLACE")
                data = json.dumps({"choices": [{"message": {"content": reply}}]}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data))); self.end_headers()
                self.wfile.write(data)
            def log_message(self, *a):
                pass
        self.srv = HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.srv.server_port}/v1"


class TestModelTeam(Base):
    def test_model_plan_and_run_proposal_not_written(self):
        fake = FakeModel()
        try:
            self.ws.config = LLMConfig(fake.url, "fake")
            run = self.team.run("把 hello 改成 hi")
            self.assertEqual(run.mode, "model")
            self.assertEqual(run.status, "awaiting_confirm")
            self.assertIn("hello", (self.root / "app.py").read_text())  # 模型也不能直接写
        finally:
            fake.srv.shutdown()

    def test_unreachable_endpoint_honest_error(self):
        self.ws.config = LLMConfig("http://127.0.0.1:9/v1", "fake")
        with self.assertRaises(ConnectionError):
            self.team.plan("给 greet 加校验")  # 真请求失败诚实报错，不降级假装


class TestCli(Base):
    def test_cli_team_flow(self):
        root = str(self.root)
        self.assertEqual(cli_main(["--root", root, "team-plan", "给 greet 加校验"]), 0)
        self.assertEqual(cli_main(["--root", root, "team-run", "把 hello 改成你好",
                                   "--file", "app.py", "--search", "hello",
                                   "--replace", "你好", "--export", "rec.json"]), 0)
        self.assertIn("hello", (self.root / "app.py").read_text())  # 未落盘
        self.assertTrue((self.root / "rec.json").exists())
        pid = self.ws.proposals()[-1].id
        self.assertEqual(cli_main(["--root", root, "team-review", pid]), 0)
        self.assertEqual(cli_main(["--root", root, "team-list"]), 0)
        rid = self.team.list_runs()[-1].id
        self.assertEqual(cli_main(["--root", root, "team-status", rid]), 0)
        self.assertEqual(cli_main(["--root", root, "team-export", rid]), 0)


if __name__ == "__main__":
    unittest.main()
