"""工具调用 harness + 多会话管理 + 端点档案 + 中文编码准则库（v1.3 新增）。

思路借鉴（只学机制、代码与文案全自写，见 RESEARCH.md v1.3 追加）：
- DeepSeek Harness / claw-code：Agent=模型+Harness，工具注册表、执行前审批、
  追加式会话日志、沙箱失败即拒绝（fail-closed）。
- opencode / T3 Code：多会话（thread）并存、会话内切模型端点、上下文清单可见。
- karpathy-skills / ponytail：简洁优先、YAGNI 阶梯等准则——此处为自写中文版，
  不复制其原文。

安全不变：写文件仍只能生成提案（看 diff 确认才落盘）；命令仍白名单+显式确认
+超时+无 shell；路径一律经 Workspace.resolve 沙箱校验；api_key 不进会话、
不进导出、列表只显示掩码。
"""
import hashlib, json, os, re, time, urllib.request, urllib.error
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .core import (LLMConfig, NeedConfirm, SandboxError, VERSION,
                   is_sensitive_path,
                   config_path, load_config, save_config)

# ---------------------------------------------------------------- token 估算
_CJK = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")


def estimate_tokens(text):
    """粗估 token 数（无分词器时的诚实近似，UI/报告须标注「估算」）：
    汉字约 1.5 字/token，其余字符约 4 字符/token。"""
    if not text:
        return 0
    cjk = len(_CJK.findall(text))
    rest = len(text) - cjk
    return max(1, round(cjk / 1.5 + rest / 4))


# ---------------------------------------------------------------- 准则库（自写）
GUIDELINES = {
    "先想后写": "动手前先说清假设与不确定点；需求有两种理解时都列出来，不要闷头选一种；"
                "有更简单的做法先提出来；看不懂就停下来问，不要猜。",
    "简洁优先": "用能解决问题的最少代码；不做没人要求的功能、配置项和「以后可能用得上」"
                "的灵活性；只用一次的东西不抽抽象层；写了 200 行能压到 50 行就重写。",
    "极简阶梯": "写新代码前依次问：这功能真需要吗（不需要就跳过并说明）→ 代码库里已有"
                "可复用的吗 → 标准库能做吗 → 平台原生功能能做吗 → 已装依赖能做吗 →"
                "一行能写完吗 → 都不行才写最小实现。绝不为省几行砍掉校验、安全与错误处理。",
    "外科手术": "只改任务必须改的地方；不顺手重构、改格式、改注释；沿用现有风格；"
                "自己改动产生的无用导入/变量要清掉，原本就有的死代码只提醒不擅删；"
                "每一行改动都应能对应到用户的要求。",
    "目标可验证": "把任务变成可检查的目标：修 bug 先写能复现的测试，改功能先定验收标准；"
                  "多步任务每步写明怎么验证；跑通验证才算完成，没验证就明说没验证。",
    "安全确认": "写文件、跑命令、删东西前先展示将要发生什么并取得确认；危险命令"
                "（删除/推送/下载执行/提权）默认拒绝；不确定影响范围时先只读摸清。",
}


def guideline_prompt(names=None):
    """把选中的准则拼成可注入系统提示词的文本；未知名字报错不静默忽略。"""
    names = list(GUIDELINES) if names is None else list(names)
    unknown = [n for n in names if n not in GUIDELINES]
    if unknown:
        raise ValueError(f"未知准则：{', '.join(unknown)}（可选：{', '.join(GUIDELINES)}）")
    return "\n".join(f"- 【{n}】{GUIDELINES[n]}" for n in names)


# ---------------------------------------------------------------- 多会话
@dataclass
class Session:
    id: str
    title: str
    created: float = field(default_factory=time.time)
    updated: float = field(default_factory=time.time)
    context_files: list = field(default_factory=list)   # 工作区相对路径清单
    messages: list = field(default_factory=list)        # {role, content, t}
    guidelines: list = field(default_factory=list)      # 选中的准则名
    endpoint: str = ""                                  # 端点档案名（不存 key）


class SessionStore:
    """多会话管理：存 <root>/.puppy-code/sessions.json。
    学 T3 Code/opencode 的 thread 列表：多会话并存、上下文清单与 token 估算
    可见、可导出/恢复；导出不含任何密钥。"""

    def __init__(self, ws):
        self.ws = ws
        self.file = ws.state / "sessions.json"

    def _load(self):
        if self.file.exists():
            try:
                return [Session(**d) for d in json.loads(
                    self.file.read_text(encoding="utf-8"))]
            except Exception:
                return []
        return []

    def _save(self, sessions):
        self.ws.state.mkdir(exist_ok=True)
        self.file.write_text(json.dumps([asdict(s) for s in sessions],
                                        ensure_ascii=False, indent=2),
                             encoding="utf-8")

    def create(self, title, context_files=(), guidelines=(), endpoint=""):
        title = (title or "").strip() or "未命名会话"
        guideline_prompt(guidelines)  # 先校验准则名，错了不建会话
        ctx = [self.ws.rel(self.ws.resolve(p)) for p in context_files]  # 沙箱校验
        bad = [x for x in ctx if is_sensitive_path(x)]
        if bad:
            raise ValueError(f"敏感文件不能进会话上下文（防发给模型）：{', '.join(bad)}")
        sid = hashlib.sha1(f"{title}{time.time()}".encode()).hexdigest()[:8]
        s = Session(sid, title, context_files=list(dict.fromkeys(ctx)),
                    guidelines=list(guidelines), endpoint=endpoint)
        sessions = self._load(); sessions.append(s); self._save(sessions)
        self.ws._log("session-new", f"{sid} {title}"[:200])
        return s

    def list(self):
        return sorted(self._load(), key=lambda s: -s.updated)

    def get(self, sid):
        s = next((x for x in self._load() if x.id == sid), None)
        if not s:
            raise KeyError(f"会话不存在：{sid}")
        return s

    def _update(self, s):
        sessions = self._load()
        for i, x in enumerate(sessions):
            if x.id == s.id:
                s.updated = time.time(); sessions[i] = s; self._save(sessions)
                return s
        raise KeyError(f"会话不存在：{s.id}")

    def delete(self, sid, confirmed=False):
        if not confirmed:
            raise NeedConfirm("删除会话是重要操作：请显式确认（CLI 加 --yes）")
        sessions = [x for x in self._load() if x.id != sid]
        if len(sessions) == len(self._load()):
            raise KeyError(f"会话不存在：{sid}")
        self._save(sessions)
        self.ws._log("session-delete", sid)

    def add_context(self, sid, path):
        s = self.get(sid)
        rel = self.ws.rel(self.ws.resolve(path))  # 穿越直接拒绝
        if is_sensitive_path(rel):
            raise ValueError(f"敏感文件不能进会话上下文（防发给模型）：{rel}")
        if rel not in s.context_files:
            s.context_files.append(rel)
        return self._update(s)

    def remove_context(self, sid, path):
        s = self.get(sid)
        s.context_files = [p for p in s.context_files if p != path]
        return self._update(s)

    def set_guidelines(self, sid, names):
        guideline_prompt(names)
        s = self.get(sid); s.guidelines = list(names)
        return self._update(s)

    def add_message(self, sid, role, content):
        if role not in ("user", "assistant", "system"):
            raise ValueError(f"未知消息角色：{role}")
        s = self.get(sid)
        s.messages.append({"role": role, "content": content, "t": time.time()})
        return self._update(s)

    def context_manifest(self, sid):
        """上下文清单：每文件是否存在/字数/token 估算 + 消息与准则估算 + 总计。"""
        s = self.get(sid)
        rows, total = [], 0
        for rel in s.context_files:
            try:
                text = self.ws.resolve(rel).read_text(
                    encoding="utf-8", errors="ignore")
                tok = estimate_tokens(text)
                rows.append({"path": rel, "exists": True,
                             "chars": len(text), "tokens_est": tok})
                total += tok
            except (OSError, SandboxError):
                rows.append({"path": rel, "exists": False,
                             "chars": 0, "tokens_est": 0})
        msg_tok = sum(estimate_tokens(m["content"]) for m in s.messages)
        guide_tok = estimate_tokens(guideline_prompt(s.guidelines)) \
            if s.guidelines else 0
        return {"session": s.id, "title": s.title, "files": rows,
                "messages": len(s.messages), "messages_tokens_est": msg_tok,
                "guidelines": s.guidelines, "guidelines_tokens_est": guide_tok,
                "total_tokens_est": total + msg_tok + guide_tok,
                "note": "token 为估算（汉字≈1.5字/token，其余≈4字符/token），非分词器精确值"}

    def build_messages(self, sid, question, max_file_chars=6000):
        """组装发给模型的 messages：准则 + 项目规则 + 上下文文件 + 历史 + 本问。"""
        s = self.get(sid)
        system = ("你是小狗编程的编程助手。基于给出的代码库上下文回答，不确定就说不确定。"
                  "如需改代码，用 FILE:/<<<<<<< SEARCH/=======/>>>>>>> REPLACE 格式，"
                  "提案会生成 diff 等用户确认，不会直接写入。")
        if s.guidelines:
            system += "\n编码准则（须遵守）：\n" + guideline_prompt(s.guidelines)
        rules = self.ws.rules_text(4000)
        if rules:
            system += "\n--- 项目规则（用户仓库自带，须遵守） ---\n" + rules
        msgs = [{"role": "system", "content": system}]
        ctx = []
        for rel in s.context_files[:10]:
            if is_sensitive_path(rel):  # 旧会话里混入的敏感文件也拦截
                ctx.append(f"--- {rel} ---（敏感文件已拦截，未发给模型）")
                continue
            try:
                ctx.append(f"--- {rel} ---\n" + self.ws.resolve(rel).read_text(
                    encoding="utf-8", errors="ignore")[:max_file_chars])
            except (OSError, SandboxError):
                ctx.append(f"--- {rel} ---（文件已不存在，跳过）")
        if ctx:
            msgs.append({"role": "user", "content": "上下文文件：\n" + "\n".join(ctx)})
            msgs.append({"role": "assistant", "content": "已收到上下文文件。"})
        for m in s.messages[-20:]:
            if m["role"] in ("user", "assistant"):
                msgs.append({"role": m["role"], "content": m["content"]})
        msgs.append({"role": "user", "content": question})
        return msgs

    def ask(self, sid, question, endpoint_book=None):
        """在会话内提问：记录消息；有端点真请求模型（失败诚实报错），
        无端点走离线规则并明说。返回 (文本, 是否模型回答)。"""
        s = self.get(sid)
        self.add_message(sid, "user", question)
        cfg = self.ws.config
        if endpoint_book is not None and s.endpoint:
            cfg = endpoint_book.config_for(s.endpoint)  # 会话内切端点
        if not cfg.configured:
            text, _ = self.ws.ask(question, s.context_files)
            self.add_message(sid, "assistant", text)
            return text, False
        old = self.ws.config
        self.ws.config = cfg
        try:
            text = self.ws._chat(self.build_messages(sid, question))
        except ConnectionError as e:
            self.add_message(sid, "system", f"模型请求失败：{e}")
            raise
        finally:
            self.ws.config = old
        props = self.ws.parse_edit_blocks(text)
        if props:
            text += "\n\n已生成编辑提案（未写入，看 diff 后确认应用）：\n" + \
                "\n".join(f"- {p.id} {p.path}" for p in props)
        self.add_message(sid, "assistant", text)
        return text, True

    def export(self, sid, path=None):
        """导出会话 JSON（不含密钥）；给 path 时写工作区内（沙箱校验）。"""
        s = self.get(sid)
        data = {"app": "puppy-code", "version": VERSION, "kind": "session",
                "session": asdict(s), "manifest": self.context_manifest(sid)}
        text = json.dumps(data, ensure_ascii=False, indent=2)
        if path:
            p = self.ws.resolve(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
            return self.ws.rel(p)
        return text

    def import_session(self, source):
        """从导出 JSON（文本或工作区内路径）恢复会话：id 冲突换新 id，
        上下文路径逐个沙箱校验（越界的丢弃并报告），密钥字段一律剥离。"""
        if isinstance(source, str) and source.strip().startswith("{"):
            data = json.loads(source)
        else:
            data = json.loads(self.ws.resolve(source).read_text(encoding="utf-8"))
        raw = data.get("session", data)
        dropped = []
        ctx = []
        for p in raw.get("context_files", []):
            try:
                rel = self.ws.rel(self.ws.resolve(p))
                if is_sensitive_path(rel):
                    dropped.append(p)  # 敏感上下文导入时丢弃并报告
                else:
                    ctx.append(rel)
            except SandboxError:
                dropped.append(p)
        guidelines = [g for g in raw.get("guidelines", []) if g in GUIDELINES]
        sessions = self._load()
        sid = raw.get("id") or hashlib.sha1(str(time.time()).encode()).hexdigest()[:8]
        if any(x.id == sid for x in sessions):
            sid = hashlib.sha1(f"{sid}{time.time()}".encode()).hexdigest()[:8]
        msgs = [{"role": m["role"], "content": str(m.get("content", "")),
                 "t": m.get("t", time.time())}
                for m in raw.get("messages", [])
                if m.get("role") in ("user", "assistant", "system")]
        s = Session(sid, str(raw.get("title", "导入的会话"))[:100],
                    context_files=list(dict.fromkeys(ctx)), messages=msgs,
                    guidelines=guidelines,
                    endpoint=str(raw.get("endpoint", ""))[:50])
        sessions.append(s); self._save(sessions)
        self.ws._log("session-import", f"{sid} {s.title}"[:200])
        return s, dropped


# ---------------------------------------------------------------- 端点档案
class EndpointBook:
    """多模型端点档案（学 opencode 多提供商切换的机制，自写简化版）：
    存 ~/.puppy-code/endpoints.json（权限 600），use 时同步到现有单端点
    配置，ask/team 立即生效；列表只显示 key 掩码。"""

    def __init__(self, path=None):
        self.path = Path(path) if path else config_path().parent / "endpoints.json"

    def _load(self):
        if self.path.exists():
            try:
                d = json.loads(self.path.read_text(encoding="utf-8"))
                return {"active": d.get("active", ""), "profiles": d.get("profiles", {})}
            except Exception:
                pass
        return {"active": "", "profiles": {}}

    def _save(self, data):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2),
                             encoding="utf-8")
        try:
            os.chmod(self.path, 0o600)
        except OSError:
            pass

    def add(self, name, base_url, model, api_key=""):
        name = (name or "").strip()
        if not name or not re.fullmatch(r"[\w\-一-鿿]+", name):
            raise ValueError("档案名只能含字母/数字/下划线/连字符/中文")
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("base_url 必须以 http:// 或 https:// 开头")
        if not model.strip():
            raise ValueError("model 不能为空")
        data = self._load()
        old = data["profiles"].get(name, {})
        data["profiles"][name] = {
            "base_url": base_url.rstrip("/"), "model": model.strip(),
            "api_key": api_key or old.get("api_key", "")}
        self._save(data)
        return name

    def list(self):
        data = self._load()
        rows = []
        for name, p in sorted(data["profiles"].items()):
            cfg = LLMConfig(p.get("base_url", ""), p.get("model", ""),
                            p.get("api_key", ""))
            rows.append({"name": name, "base_url": cfg.base_url,
                         "model": cfg.model, "api_key": cfg.masked(),
                         "active": name == data["active"]})
        return rows

    def config_for(self, name):
        p = self._load()["profiles"].get(name)
        if not p:
            raise KeyError(f"端点档案不存在：{name}")
        return LLMConfig(p.get("base_url", ""), p.get("model", ""),
                         p.get("api_key", ""))

    def use(self, name):
        cfg = self.config_for(name)
        data = self._load(); data["active"] = name; self._save(data)
        save_config(cfg)  # 同步现有单端点配置，ask/team 无需改动即生效
        return cfg

    def remove(self, name, confirmed=False):
        if not confirmed:
            raise NeedConfirm("删除端点档案是重要操作：请显式确认（CLI 加 --yes）")
        data = self._load()
        if name not in data["profiles"]:
            raise KeyError(f"端点档案不存在：{name}")
        del data["profiles"][name]
        if data["active"] == name:
            data["active"] = ""
        self._save(data)

    def test(self, name=None, timeout=5):
        """真请求 GET /models 验证端点；连不上/格式不对诚实报错，绝不假装可用。"""
        cfg = self.config_for(name) if name else load_config()
        if not cfg.configured:
            raise ConnectionError("未配置模型端点（先 endpoint add / config set）")
        url = cfg.base_url.rstrip("/") + "/models"
        req = urllib.request.Request(url, headers={
            **({"Authorization": f"Bearer {cfg.api_key}"} if cfg.api_key else {})})
        try:
            with urllib.request.urlopen(req, timeout=max(1, min(timeout, 30))) as r:
                d = json.loads(r.read().decode())
        except urllib.error.URLError as e:
            raise ConnectionError(f"连不上模型端点 {cfg.base_url}：{e}。"
                                  "请确认本地服务（如 Ollama/LM Studio）已启动。") from e
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            raise ConnectionError(f"端点 /models 返回不是 JSON，不符合 OpenAI 兼容协议：{e}") from e
        models = [m.get("id", "") for m in d.get("data", []) if isinstance(m, dict)]
        return {"base_url": cfg.base_url, "model": cfg.model,
                "models": models, "model_available": cfg.model in models if models else None}


# ---------------------------------------------------------------- 工具 harness
# 危险命令样式：即使在白名单程序里出现也直接拒绝（双保险，学 fail-closed）
_DANGEROUS_PATTERNS = [
    (r"\brm\b|\brmdir\b|\bdel\b|\bformat\b|\bmkfs\b", "删除/格式化"),
    (r"\bgit\s+(push|reset\s+--hard|clean)\b", "git 推送/硬重置/清理"),
    (r"\b(curl|wget)\b", "下载"),
    (r"\b(sudo|chmod|chown|kill|shutdown|reboot)\b", "提权/系统操作"),
    (r"(-c\s|exec\(|eval\(|os\.system|subprocess)", "任意代码执行"),
]


def classify_command(cmd):
    """给命令分级：safe（白名单只读类）/ confirm（白名单但须确认）/
    dangerous（命中危险样式，直接拒绝）。分级只用于提示与日志，
    真正执行仍走 Workspace 白名单+确认，任何命令都不默认执行。"""
    for pat, label in _DANGEROUS_PATTERNS:
        if re.search(pat, cmd):
            return "dangerous", label
    if re.match(r"^\s*(ls|dir|pwd|echo|git\s+(status|diff|log|branch|show))\b", cmd):
        return "safe", "只读类（仍须确认才执行）"
    return "confirm", "白名单内但会实际运行程序，须确认"


class ToolHarness:
    """工具注册表 + 统一执行入口（学 DeepSeek Harness/claw-code 的 tool
    registry + 执行前审批 + 追加式日志，自写实现）：
    - read 类工具直接执行（沙箱内只读）；
    - propose 类只生成提案，绝不直接写文件；
    - command 类必须 confirmed=True 且过白名单，危险样式直接拒绝；
    - 每次调用（含被拒绝）都追加记入 .puppy-code/tool-log.jsonl。"""

    def __init__(self, ws, session_id=""):
        self.ws = ws
        self.session_id = session_id
        self.tools = {
            "read_file": ("read", "按行读文件", self._read_file),
            "search": ("read", "全文搜索", self._search),
            "search_symbol": ("read", "符号搜索", self._search_symbol),
            "list_files": ("read", "列索引文件", self._list_files),
            "repo_map": ("read", "仓库地图", self._repo_map),
            "propose_replace": ("propose", "生成替换提案（不写入）", self._propose_replace),
            "propose_write": ("propose", "生成整文件提案（不写入）", self._propose_write),
            "run_command": ("command", "跑白名单命令（须确认）", self._run_command),
        }

    def list_tools(self):
        return [{"name": n, "risk": r, "desc": d}
                for n, (r, d, _fn) in sorted(self.tools.items())]

    # ---- 各工具实现（全部复用 Workspace 的沙箱/提案/白名单，不另开后门）----
    def _read_file(self, a):
        if is_sensitive_path(a.get("path", "")):
            raise SandboxError(f"敏感文件不经工具读取（防进模型上下文）：{a.get('path')}")
        return self.ws.read_file(a["path"], int(a.get("start", 1)),
                                 a.get("end") and int(a["end"]))

    def _search(self, a):
        return [{"path": h.path, "line": h.line, "text": h.text}
                for h in self.ws.search(a["query"], bool(a.get("regex")),
                                        int(a.get("limit", 50)))]

    def _search_symbol(self, a):
        return [{"path": p, "symbol": s} for p, s in self.ws.search_symbol(a["name"])]

    def _list_files(self, a):
        return [{"path": f.path, "lang": f.lang, "lines": f.lines}
                for f in self.ws.index()]

    def _repo_map(self, a):
        return self.ws.repo_map(int(a.get("max_chars", 4000)), a.get("focus", ""))

    def _propose_replace(self, a):
        p = self.ws.propose_replace(a["path"], a["search"], a["replace"],
                                    a.get("reason", "harness 提案"))
        return {"proposal_id": p.id, "path": p.path, "diff": p.diff,
                "note": "未写入，看 diff 后 apply --yes 确认"}

    def _propose_write(self, a):
        p = self.ws.propose_write(a["path"], a["content"],
                                  a.get("reason", "harness 提案"))
        return {"proposal_id": p.id, "path": p.path, "diff": p.diff,
                "note": "未写入，看 diff 后 apply --yes 确认"}

    def _run_command(self, a):
        return self.ws.run_command(a["command"], confirmed=True,
                                   timeout=int(a.get("timeout", 30)))

    # ---- 统一入口 ----
    def execute(self, name, args=None, confirmed=False):
        args = dict(args or {})
        start = time.time()
        try:
            if name not in self.tools:
                raise KeyError(f"未知工具：{name}（可用：{', '.join(sorted(self.tools))}）")
            risk, _desc, fn = self.tools[name]
            if risk == "command":
                cmd = str(args.get("command", ""))
                level, label = classify_command(cmd)
                if level == "dangerous":
                    raise SandboxError(f"危险命令已拒绝（{label}）：{cmd}")
                self.ws.check_command(cmd)  # 白名单校验（先于确认谈）
                if not confirmed:
                    raise NeedConfirm(f"跑命令须显式确认（{label}）：{cmd}"
                                      "（CLI 加 --yes，GUI 点确认）")
            result = fn(args)
            self._log(name, args, "ok", start)
            return {"tool": name, "risk": risk, "ok": True, "result": result}
        except Exception as e:
            self._log(name, args, f"denied/error: {e}", start)
            raise

    def _log(self, name, args, status, start):
        safe = {k: (str(v)[:200] if k not in ("api_key", "content") else "…")
                for k, v in args.items()}
        try:
            self.ws.state.mkdir(exist_ok=True)
            with open(self.ws.state / "tool-log.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(
                    {"t": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "session": self.session_id, "tool": name, "args": safe,
                     "status": status[:300],
                     "ms": round((time.time() - start) * 1000)},
                    ensure_ascii=False) + "\n")
        except OSError:
            pass

    def tool_log(self, limit=50):
        p = self.ws.state / "tool-log.jsonl"
        if not p.exists():
            return []
        rows = []
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows
