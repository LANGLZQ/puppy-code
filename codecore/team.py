"""智能体团队模式（v1.1.0）：规划 / 执行 / 审查 / 测试 四角色分工。

借鉴思路（只学优点、代码全自写，见 RESEARCH.md v1.1 追加）：
- hermes-agent / CrewAI：角色=岗位说明书（职责+工具子集），任务带负责角色与依赖，
  无依赖的只读子任务并行、结果汇总给下一阶段。
- AutoGPT / MetaGPT：目标先拆成子任务清单（DAG），按依赖推进，不搞无界自主循环。
- AutoGen / LangGraph：状态机式流转 + 人工确认闸门（写操作停在「待确认」）。
- OpenHands：动作风险分级——审查角色对提案 diff 做规则化风险提示。

安全铁律（与 v1.0 一致，团队模式不放宽）：
- 只有执行角色能生成编辑提案，且走现有提案机制；绝不自动落盘，
  写入仍需用户看 diff 后显式确认（apply --yes / GUI 确认），检查点/undo 不变。
- 规划/审查/测试角色只读；测试角色只给建议命令，不自动跑（跑命令仍走白名单+确认）。
- 没配模型端点：离线规则拆解并明说「非 AI」；配了端点：真请求，
  失败诚实报错并把任务标失败，绝不悄悄降级假装。
"""
import hashlib, json, re, threading, time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from .core import VERSION

ROLES = {
    "planner":  {"name": "规划", "readonly": True,
                 "desc": "拆目标为子任务清单（依赖/负责角色/只读或写），并行只读摸清现状"},
    "executor": {"name": "执行", "readonly": False,
                 "desc": "基于汇总上下文生成编辑提案（只提案，绝不自动写入）"},
    "reviewer": {"name": "审查", "readonly": True,
                 "desc": "检查提案 diff 风险：改动规模/敏感路径/密钥样式/危险代码"},
    "tester":   {"name": "测试", "readonly": True,
                 "desc": "找相关测试文件、给验证命令建议（不自动运行）"},
}
STATUS = {"todo": "待办", "doing": "进行", "awaiting_confirm": "待确认",
          "done": "完成", "failed": "失败"}


@dataclass
class TeamTask:
    id: str
    title: str
    role: str                      # planner/executor/reviewer/tester
    kind: str                      # search/symbol/read/propose/review/test-plan
    readonly: bool = True
    depends_on: list = field(default_factory=list)
    status: str = "todo"
    detail: str = ""               # 关键词/文件路径等执行参数
    result: str = ""
    proposal_ids: list = field(default_factory=list)
    review: list = field(default_factory=list)   # 审查发现 [{level,msg}]
    started: float = 0.0
    finished: float = 0.0
    thread: str = ""


@dataclass
class TeamRun:
    id: str
    goal: str
    mode: str                      # offline（离线规则）/ model（模型端点）
    tasks: list = field(default_factory=list)
    status: str = "todo"
    created: float = field(default_factory=time.time)
    max_concurrent: int = 0        # 只读并行实测最大并发（自检证据）
    note: str = ""


# ---------------- 依赖图 ----------------
def topo_layers(tasks):
    """按依赖分层：同层无相互依赖，可并行。环/未知依赖直接报错。"""
    by_id = {t.id: t for t in tasks}
    for t in tasks:
        for d in t.depends_on:
            if d not in by_id:
                raise ValueError(f"子任务 {t.id} 依赖不存在的 {d}")
    done, layers, rest = set(), [], list(tasks)
    while rest:
        layer = [t for t in rest if all(d in done for d in t.depends_on)]
        if not layer:
            raise ValueError("子任务依赖成环，无法排序：" + ", ".join(t.id for t in rest))
        layers.append(layer)
        done.update(t.id for t in layer)
        rest = [t for t in rest if t.id not in done]
    return layers


# ---------------- 审查角色：diff 风险规则（自写） ----------------
SENSITIVE_PATH = re.compile(
    r"(^|/)(\.env|\.ssh|credentials?|secrets?|id_rsa|\.github/workflows)(/|$|\.)"
    r"|\.(pem|key|p12)$|(auth|password|passwd|token|security)", re.I)
SECRET_PATTERNS = [
    (re.compile(r"sk-[A-Za-z0-9]{16,}"), "疑似 API 密钥（sk-…）"),
    (re.compile(r"AKIA[0-9A-Z]{16}"), "疑似 AWS Access Key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "疑似私钥内容"),
    (re.compile(r"(?i)(api[_-]?key|password|passwd|secret|token)\s*=\s*['\"][^'\"]{6,}['\"]"),
     "疑似硬编码密钥/密码赋值"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._-]{16,}"), "疑似 Bearer 令牌"),
]
DANGER_PATTERNS = [
    (re.compile(r"\b(eval|exec)\s*\("), "新增 eval/exec 动态执行"),
    (re.compile(r"os\.system|shell\s*=\s*True"), "新增 shell 命令执行"),
    (re.compile(r"rm\s+-rf|shutil\.rmtree"), "新增递归删除"),
    (re.compile(r"curl[^|]*\|\s*(sh|bash)"), "新增 curl 管道执行脚本"),
    (re.compile(r"verify\s*=\s*False"), "关闭 TLS 证书校验"),
]


def review_proposal(prop):
    """审查单个提案，返回 (风险等级 low/medium/high, 发现列表)。只读不改提案。"""
    findings = []
    added = [l[1:] for l in prop.diff.splitlines()
             if l.startswith("+") and not l.startswith("+++")]
    removed = [l[1:] for l in prop.diff.splitlines()
               if l.startswith("-") and not l.startswith("---")]
    changed = len(added) + len(removed)
    findings.append({"level": "info",
                     "msg": f"改动 {changed} 行（+{len(added)}/-{len(removed)}），文件 {prop.path}"})
    if changed > 200:
        findings.append({"level": "high", "msg": "改动超过 200 行，建议拆小再确认"})
    elif changed > 50:
        findings.append({"level": "medium", "msg": "改动超过 50 行，请逐段看 diff"})
    if prop.old == "":
        findings.append({"level": "info", "msg": "新建文件（回滚即删除）"})
    if removed and len(added) < len(removed) * 0.3 and len(removed) >= 10:
        findings.append({"level": "medium", "msg": "删除远多于新增，确认不是误删大段代码"})
    if SENSITIVE_PATH.search(prop.path):
        findings.append({"level": "high", "msg": f"敏感路径：{prop.path}，确认前请仔细核对"})
    added_text = "\n".join(added)
    for pat, msg in SECRET_PATTERNS:
        if pat.search(added_text):
            findings.append({"level": "high", "msg": msg + "——不要把密钥写进代码"})
    for pat, msg in DANGER_PATTERNS:
        if pat.search(added_text):
            findings.append({"level": "medium", "msg": msg})
    if re.search(r"\b(TODO|FIXME|XXX)\b", added_text):
        findings.append({"level": "info", "msg": "新增 TODO/FIXME 标记"})
    levels = {f["level"] for f in findings}
    risk = "high" if "high" in levels else "medium" if "medium" in levels else "low"
    return risk, findings


# ---------------- 团队编排 ----------------
class Team:
    """绑定一个 Workspace。运行记录存 <root>/.puppy-code/team-runs.json。"""

    def __init__(self, ws):
        self.ws = ws
        self._active = 0
        self._lock = threading.Lock()

    # ----- 规划角色：拆解 -----
    def plan(self, goal):
        """只拆解不执行。无端点=离线规则（明说非 AI）；有端点=真请求模型拆解。"""
        goal = (goal or "").strip()
        if not goal:
            raise ValueError("团队目标不能为空")
        if self.ws.config.configured:
            run = self._plan_with_model(goal)
        else:
            run = self._plan_offline(goal)
        topo_layers(run.tasks)  # 校验依赖图
        self._save_run(run)
        self.ws._log("team-plan", f"{run.id} {goal[:120]}")
        return run

    def _plan_offline(self, goal):
        words = [w for w in re.findall(r"[A-Za-z_]{3,}|[\u4e00-\u9fff]{2,}", goal)][:3]
        tasks, n = [], 0
        def add(title, role, kind, readonly, deps, detail=""):
            nonlocal n; n += 1
            t = TeamTask(f"T{n}", title, role, kind, readonly, list(deps), detail=detail)
            tasks.append(t); return t.id
        readonly_ids = []
        for w in words:
            readonly_ids.append(add(f"全文搜索「{w}」定位相关代码", "planner", "search", True, [], w))
        if words:
            readonly_ids.append(add(f"符号分析「{words[0]}」找定义", "planner", "symbol", True, [], words[0]))
        # 找最相关文件并行读（与搜索同层并行，结果汇总给执行角色）
        related = []
        for w in words:
            for h in self.ws.search(w, limit=5):
                if h.path not in related:
                    related.append(h.path)
        for path in related[:2]:
            readonly_ids.append(add(f"读文件 {path} 确认现状", "planner", "read", True, [], path))
        if not readonly_ids:
            readonly_ids.append(add("解释代码库结构摸清现状", "planner", "explain", True, []))
        exec_id = add("生成编辑提案（不落盘，等你确认）", "executor", "propose", False, readonly_ids)
        review_id = add("审查提案 diff 风险", "reviewer", "review", True, [exec_id])
        add("找相关测试并给验证命令建议", "tester", "test-plan", True, [review_id])
        return TeamRun(self._new_id(goal), goal, "offline", tasks,
                       note="离线规则拆解（非 AI）：未配置模型端点，子任务由关键词/结构规则生成")

    def _plan_with_model(self, goal):
        prompt = (
            "你是规划角色。把目标拆成子任务，只输出 JSON 数组，不要解释。每项字段："
            "title, role(planner/executor/reviewer/tester), kind(search/symbol/read/propose/review/test-plan),"
            " readonly(bool), depends_on(子任务序号数组，从1开始), detail(关键词或文件路径)。"
            "规则：search/symbol/read 必须 readonly=true 且互不依赖（可并行）；"
            "必须有且仅有一个 executor 的 propose（readonly=false）；review 依赖 propose；"
            "test-plan 依赖 review。\n"
            f"代码库结构：\n{self.ws.explain()[:2000]}\n目标：{goal}")
        text = self.ws._chat([{"role": "user", "content": prompt}])  # 失败抛 ConnectionError，诚实报错
        m = re.search(r"\[.*\]", text, re.S)
        if not m:
            raise ValueError("模型拆解返回不是 JSON 数组，已中止（未降级假装）："
                             + text[:200])
        try:
            items = json.loads(m.group(0))
        except json.JSONDecodeError as e:
            raise ValueError(f"模型拆解 JSON 解析失败，已中止：{e}") from e
        tasks = []
        for i, it in enumerate(items, 1):
            role = it.get("role", "planner")
            if role not in ROLES:
                raise ValueError(f"模型拆解含未知角色 {role}，已中止")
            kind = it.get("kind", "search")
            readonly = bool(it.get("readonly", True))
            if kind == "propose":
                readonly = False
            if role != "executor":
                readonly = True  # 除执行外一律强制只读，模型说了不算
            deps = [f"T{int(d)}" for d in it.get("depends_on", []) if int(d) != i]
            tasks.append(TeamTask(f"T{i}", str(it.get("title", f"子任务{i}"))[:120],
                                  role, kind, readonly, deps,
                                  detail=str(it.get("detail", ""))[:200]))
        if not any(t.kind == "propose" for t in tasks):
            raise ValueError("模型拆解缺少执行角色的提案子任务，已中止")
        return TeamRun(self._new_id(goal), goal, "model", tasks,
                       note=f"模型拆解（{self.ws.config.model}），角色只读约束已强制校验")

    @staticmethod
    def _new_id(goal):
        return hashlib.sha1(f"{goal}{time.time()}".encode()).hexdigest()[:8]

    # ----- 执行：分层推进，只读并行 -----
    def run(self, goal, replace_spec=None, max_workers=4):
        """拆解并推进：只读子任务线程池真并行；提案生成后停在待确认，绝不自动落盘。
        replace_spec=(path, search, replace) 时执行角色按明确替换生成提案（离线可用）。"""
        run = self.plan(goal)
        run.status = "doing"
        context = []  # 只读结果汇总（学 CrewAI context 传递）
        for layer in topo_layers(run.tasks):
            readonly = [t for t in layer if t.readonly]
            write = [t for t in layer if not t.readonly]
            if readonly:
                workers = max(1, min(max_workers, len(readonly)))
                # 首批只读子任务在起跑线汇合后同时开工（真并行，而非快任务先跑完）
                barrier = threading.Barrier(workers) if workers > 1 else None
                def job(idx_task):
                    idx, t = idx_task
                    with self._lock:  # 先登记在跑，再汇合起跑，峰值如实反映并行度
                        self._active += 1
                        run.max_concurrent = max(run.max_concurrent, self._active)
                    try:
                        if barrier is not None and idx < workers:
                            try:
                                barrier.wait(timeout=5)
                            except threading.BrokenBarrierError:
                                pass
                        self._do_readonly(run, t, context, counted=True)
                    finally:
                        with self._lock:
                            self._active -= 1
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    list(pool.map(job, enumerate(readonly)))
            for t in write:  # 写类（提案）串行，且只生成提案
                self._do_propose(run, t, context, replace_spec)
            if any(t.status == "failed" for t in layer):
                for t in run.tasks:
                    if t.status == "todo":
                        t.status = "failed"
                        t.result = "上游子任务失败，未执行"
                break
        run.status = ("failed" if any(t.status == "failed" for t in run.tasks)
                      else "awaiting_confirm" if any(t.status == "awaiting_confirm" for t in run.tasks)
                      else "done")
        self._save_run(run)
        self.ws._log("team-run", f"{run.id} {run.status}")
        return run

    def _track(self, run, task, fn, counted=False):
        task.status = "doing"; task.started = time.time()
        task.thread = threading.current_thread().name
        if not counted:
            with self._lock:
                self._active += 1
                run.max_concurrent = max(run.max_concurrent, self._active)
        try:
            fn()
        except Exception as e:  # 失败诚实记录，不吞
            task.status = "failed"; task.result = f"失败：{e}"
        finally:
            if not counted:
                with self._lock:
                    self._active -= 1
            task.finished = time.time()

    def _do_readonly(self, run, task, context, counted=False):
        def work():
            ws = self.ws
            if task.kind == "search":
                hits = ws.search(task.detail, limit=10)
                task.result = (f"命中 {len(hits)} 处：" +
                               "; ".join(f"{h.path}:{h.line}" for h in hits[:6])) if hits else "无命中"
            elif task.kind == "symbol":
                syms = ws.search_symbol(task.detail)
                task.result = ("符号：" + ", ".join(f"{p}::{s}" for p, s in syms[:8])) or "无此符号"
            elif task.kind == "read":
                task.result = ws.read_file(task.detail, 1, 60)[:3000]
            elif task.kind == "explain":
                task.result = ws.explain()[:3000]
            elif task.kind == "review":
                task.result, task.review = self._review_all(run)
            elif task.kind == "test-plan":
                task.result = self._test_plan(run)
            else:
                task.result = f"未知只读子任务类型 {task.kind}，跳过"
            if task.kind in ("search", "symbol", "read", "explain"):
                with self._lock:
                    context.append(f"[{task.id} {task.title}] {task.result[:1500]}")
            task.status = "done"
        self._track(run, task, work, counted=counted)

    def _do_propose(self, run, task, context, replace_spec):
        def work():
            if replace_spec:
                path, search, replace = replace_spec
                prop = self.ws.propose_replace(path, search, replace,
                                               f"团队执行角色（运行 {run.id}）")
                task.proposal_ids = [prop.id]
                task.result = f"已生成提案 {prop.id}（{prop.path}），未写入，等你看 diff 确认"
                task.status = "awaiting_confirm"
            elif self.ws.config.configured:
                prompt = ("你是执行角色。基于上下文为目标生成代码修改，只用格式：\n"
                          "FILE: 相对路径\n<<<<<<< SEARCH\n原文\n=======\n新文\n>>>>>>> REPLACE\n"
                          "提案只会生成 diff 等用户确认，不会直接写入。\n"
                          f"目标：{run.goal}\n上下文汇总：\n" + "\n".join(context)[:6000])
                text = self.ws._chat([{"role": "user", "content": prompt}])  # 真请求，失败抛错标失败
                props = self.ws.parse_edit_blocks(text)
                if props:
                    task.proposal_ids = [p.id for p in props]
                    task.result = ("已生成提案 " + ", ".join(task.proposal_ids) +
                                   "，未写入，等你看 diff 确认")
                    task.status = "awaiting_confirm"
                else:
                    task.result = "模型回复里没有可落地的 SEARCH/REPLACE 块，未生成提案（诚实标注）：" + text[:300]
                    task.status = "done"
            else:
                # 离线不假装能写代码：明说需要什么
                task.result = ("离线模式无法凭空生成代码修改（非 AI，不假装）。请二选一："
                               "①配置本地模型端点后重跑；②用 team-run --file/--search/--replace "
                               "给明确替换，执行角色立即生成提案。")
                task.status = "done"
        self._track(run, task, work)
        # _track 只在异常时标失败；成功路径的状态由 work 设置，勿覆盖 awaiting_confirm

    def _review_all(self, run):
        props = {p.id: p for p in self.ws.proposals()}
        ids = [pid for t in run.tasks for pid in t.proposal_ids]
        if not ids:
            return "无提案可审查（执行角色未生成提案）", []
        lines, all_findings = [], []
        for pid in ids:
            if pid not in props:
                lines.append(f"提案 {pid} 不存在，无法审查"); continue
            risk, findings = review_proposal(props[pid])
            all_findings += [{"proposal": pid, **f} for f in findings]
            lines.append(f"提案 {pid}（{props[pid].path}）风险={risk}：" +
                          "；".join(f"[{f['level']}] {f['msg']}" for f in findings))
        return "\n".join(lines), all_findings

    def _test_plan(self, run):
        tests = [f.path for f in self.ws.index()
                 if "test" in f.path.lower() or f.path.startswith("tests/")]
        cmd = "python -m unittest discover -s tests" if tests else "（未发现测试文件，建议先补测试）"
        return (f"相关测试文件：{', '.join(tests[:10]) or '无'}\n"
                f"建议验证命令（需你确认后用 run --yes 跑，团队不自动运行）：{cmd}")

    # ----- 状态同步 / 持久化 / 导出 -----
    def sync(self, run):
        """提案被确认应用后，执行子任务 待确认→完成，运行状态随之更新。"""
        props = {p.id: p for p in self.ws.proposals()}
        for t in run.tasks:
            if t.status == "awaiting_confirm" and t.proposal_ids:
                states = [props[pid].status for pid in t.proposal_ids if pid in props]
                if states and all(s == "applied" for s in states):
                    t.status = "done"; t.result += "；提案已确认写入"
                elif states and all(s == "rejected" for s in states):
                    t.status = "failed"; t.result += "；提案已被拒绝"
        if run.status == "awaiting_confirm" and not any(
                t.status == "awaiting_confirm" for t in run.tasks):
            run.status = "failed" if any(t.status == "failed" for t in run.tasks) else "done"
        self._save_run(run)
        return run

    def _runs_file(self):
        return self.ws.state / "team-runs.json"

    def _load_runs(self):
        p = self._runs_file()
        if p.exists():
            try:
                runs = []
                for d in json.loads(p.read_text(encoding="utf-8")):
                    d["tasks"] = [TeamTask(**t) for t in d.get("tasks", [])]
                    runs.append(TeamRun(**d))
                return runs
            except Exception:
                return []
        return []

    def _save_run(self, run):
        runs = [r for r in self._load_runs() if r.id != run.id] + [run]
        self.ws.state.mkdir(exist_ok=True)
        self._runs_file().write_text(
            json.dumps([asdict(r) for r in runs], ensure_ascii=False, indent=2),
            encoding="utf-8")

    def list_runs(self):
        return self._load_runs()

    def get_run(self, run_id):
        run = next((r for r in self._load_runs() if r.id == run_id), None)
        if not run:
            raise KeyError(f"团队运行不存在：{run_id}")
        return self.sync(run)

    def export_json(self, run_id, rel_path=None):
        """导出运行记录 JSON。给路径则写进工作区沙箱内（用户显式命令），否则返回文本。"""
        run = self.get_run(run_id)
        text = json.dumps({"version": VERSION, "exported_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "run": asdict(run)}, ensure_ascii=False, indent=2)
        if rel_path:
            p = self.ws.resolve(rel_path)  # 沙箱校验，防穿越
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            self.ws._log("team-export", f"{run_id} {rel_path}")
            return str(p)
        return text


def format_run(run):
    lines = [f"团队运行 {run.id}　目标：{run.goal}",
             f"模式：{'模型端点' if run.mode == 'model' else '离线规则（非 AI）'}　"
             f"状态：{STATUS.get(run.status, run.status)}　只读并行峰值：{run.max_concurrent}"]
    if run.note:
        lines.append(run.note)
    lines.append("角色：" + "；".join(f"{v['name']}({'只读' if v['readonly'] else '提案'})"
                                      for v in ROLES.values()))
    for t in run.tasks:
        deps = f" 依赖:{','.join(t.depends_on)}" if t.depends_on else ""
        lines.append(f"{t.id} [{STATUS.get(t.status, t.status)}] "
                     f"{ROLES[t.role]['name']}·{'只读' if t.readonly else '写(提案)'} "
                     f"{t.title}{deps}")
        if t.result:
            lines.append("    " + t.result.replace("\n", "\n    ")[:1200])
    if run.status == "awaiting_confirm":
        lines.append("⏸ 有提案待确认：看 diff 后 apply <提案id> --yes 写入（团队绝不自动落盘）")
    return "\n".join(lines)
