"""终端助手模式（v1.3 D组）：项目上下文（git 状态/文件树）、自然语言→
命令建议（确认才执行）、会话历史、斜杠命令、沙箱式只读默认。
学 Gemini CLI / Claude Code / Codex / Aider 公开机制自写，纯标准库，无广告。
诚实标注：建议是离线规则映射，不是大模型理解；执行仍走 core 白名单+确认，
只读默认下写类意图一律只建议不执行；这不是 OS 级沙箱（无 Seatbelt/Docker）。
"""
from __future__ import annotations
import json, re, shlex, subprocess, time
from pathlib import Path
from .core import Workspace, SandboxError, NeedConfirm

READONLY, WRITE = "readonly", "write"
SLASH_HELP = """斜杠命令：
  /help            本帮助
  /context         项目上下文（git 状态/文件树/语言统计）
  /tree            文件树        /git     git 状态摘要
  /search <词>     全文搜索      /plan <任务>  只读计划草稿
  /suggest <需求>  自然语言→命令建议（只建议，不执行）
  /run <需求>      建议并在你确认后执行（只读模式下写类拒绝）
  /history [n]     会话历史      /mode [readonly|write]  查看/切换模式
  /exit            退出
直接输入自然语言 = /suggest；默认只读，任何命令都要你确认才跑。"""

def _git(root, *args):
    try:
        r = subprocess.run(["git", *args], cwd=root, capture_output=True,
                           text=True, timeout=10, shell=False)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""

def collect_context(ws: Workspace, max_tree_lines=60):
    """只读收集：git 分支/脏文件/最近提交、文件树、语言统计、规则文件。"""
    files = ws.index()
    langs = {}
    for f in files: langs[f.lang] = langs.get(f.lang, 0) + 1
    branch = _git(ws.root, "branch", "--show-current")
    status = _git(ws.root, "status", "--porcelain")
    dirty = [ln[3:] for ln in status.splitlines() if ln.strip()][:30]
    last = _git(ws.root, "log", "-1", "--oneline")
    return {"root": str(ws.root), "is_git": bool(branch or last),
            "branch": branch or None, "dirty_files": dirty,
            "dirty_count": len(status.splitlines()) if status else 0,
            "last_commit": last or None, "file_count": len(files),
            "total_lines": sum(f.lines for f in files), "languages": langs,
            "rules": [r["path"] for r in ws.project_rules()],
            "tree": "\n".join(ws.tree().splitlines()[:max_tree_lines])}

def format_context(ctx):
    lines = [f"📁 {ctx['root']} · {ctx['file_count']} 个文本文件 · {ctx['total_lines']} 行",
             "语言：" + ("、".join(f"{k}×{v}" for k, v in sorted(
                 ctx["languages"].items(), key=lambda x: -x[1])) or "无")]
    if ctx["is_git"]:
        lines.append(f"🌿 git 分支 {ctx['branch'] or '?'} · 未提交 {ctx['dirty_count']} 个"
                     + (f"（{', '.join(ctx['dirty_files'][:8])}）" if ctx["dirty_files"] else ""))
        if ctx["last_commit"]: lines.append(f"最近提交：{ctx['last_commit']}")
    else:
        lines.append("🌿 非 git 仓库（或 git 不可用）")
    lines.append("项目规则：" + ("、".join(ctx["rules"]) or "无（可放 AGENTS.md）"))
    lines += ["文件树：", ctx["tree"]]
    return "\n".join(lines)

# 自然语言→命令建议：(关键词, argv模板, 风险, 说明)；{q}=提取的搜索词
_RULES = [
    (("跑测试", "运行测试", "单元测试", "test"), ["python3", "-m", "unittest", "discover", "-s", "tests"],
     "low", "跑 tests/ 单元测试"),
    (("git 状态", "改了什么", "有哪些改动", "status"), ["git", "status", "--short"], "low", "看 git 改动"),
    (("最近提交", "提交记录", "git log"), ["git", "log", "--oneline", "-10"], "low", "看最近 10 次提交"),
    (("差异", "diff"), ["git", "diff", "--stat"], "low", "看改动统计"),
    (("分支", "branch"), ["git", "branch"], "low", "列分支"),
    (("文件列表", "有哪些文件", "列文件", "ls"), ["ls", "-la"], "low", "列当前目录"),
    (("当前目录", "在哪", "pwd"), ["pwd"], "low", "显示当前目录"),
    (("python 版本", "python版本"), ["python3", "--version"], "low", "看 Python 版本"),
]
_BLOCKED = ("删除", "rm ", "推送", "push", "安装", "pip install", "格式化硬盘",
            "重置", "reset --hard", "强制", "sudo", "关机", "下载并运行")
_SEARCH_RE = re.compile(r"(?:搜索|查找|找一下|grep)\s*[「\"']?(.+?)[」\"']?\s*$")

def suggest_command(text):
    """返回建议 dict 或 None。永不执行；blocked 意图明确拒绝建议可执行命令。"""
    t = (text or "").strip()
    if not t: return None
    low = t.lower()
    if any(b in low for b in _BLOCKED):
        return {"argv": None, "command": None, "risk": "blocked", "write": True,
                "reason": "涉及删除/推送/安装等高风险或写操作，终端助手不生成可执行命令；"
                          "请你自己核对后在终端手动执行。", "requires_confirm": True}
    m = _SEARCH_RE.search(t)
    if m and m.group(1).strip():
        q = m.group(1).strip()
        return {"argv": ["grep", "-rn", q, "."], "command": f"grep -rn {shlex.quote(q)} .",
                "risk": "low", "write": False, "reason": f"全文搜索「{q}」（也可 /search {q} 走内置索引）",
                "requires_confirm": True}
    for words, argv, risk, reason in _RULES:
        if any(w in low for w in words):
            return {"argv": argv, "command": " ".join(shlex.quote(a) for a in argv),
                    "risk": risk, "write": False, "reason": reason, "requires_confirm": True}
    return None

class SessionHistory:
    """终端会话历史 jsonl（.puppy-code/terminal-session.jsonl），坏行跳过。"""
    def __init__(self, ws: Workspace):
        self.path = ws.state / "terminal-session.jsonl"
    def append(self, role, text):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "role": role, "text": str(text)[:2000]},
                                   ensure_ascii=False) + "\n")
        except OSError:
            pass
    def load(self, limit=50):
        if not self.path.exists(): return []
        rows = []
        for line in self.path.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
            try: rows.append(json.loads(line))
            except json.JSONDecodeError: continue
        return rows
    def search(self, keyword, limit=50):
        return [r for r in self.load(1000) if keyword.lower() in r.get("text", "").lower()][-limit:]

class TerminalAssistant:
    """只读默认。handle() 返回文本；执行命令必须 confirm=True 且过白名单。"""
    def __init__(self, root=".", mode=READONLY):
        if mode not in (READONLY, WRITE): raise ValueError(f"未知模式：{mode}")
        self.ws = Workspace(root); self.mode = mode
        self.history = SessionHistory(self.ws); self.should_exit = False
    def set_mode(self, mode, confirm=False):
        if mode not in (READONLY, WRITE): return f"未知模式 {mode}（readonly/write）"
        if mode == WRITE and not confirm:
            return "⛔ 切到 write 模式需确认（/mode write --yes）；仍不会绕过命令白名单与逐条确认。"
        self.mode = mode
        return f"模式已切到 {mode}" + ("（只读：写类意图只建议不执行）" if mode == READONLY else "")
    def execute_suggestion(self, suggestion, confirm=False):
        if not suggestion or not suggestion.get("command"):
            return "没有可执行命令（建议为空或已被拦截）。"
        if suggestion.get("write") and self.mode == READONLY:
            return "⛔ 只读模式拒绝执行写类命令；先 /mode write --yes 再逐条确认。"
        if not confirm:
            return (f"建议命令：{suggestion['command']}\n说明：{suggestion['reason']}（风险 {suggestion['risk']}）\n"
                    "未确认，未执行。确认后用 /run <需求> 并回答 y，或 CLI 加 --yes。")
        try:
            r = self.ws.run_command(suggestion["command"], confirmed=True)
        except (SandboxError, NeedConfirm, ValueError) as e:
            return f"⛔ 白名单拦截，未执行：{e}"
        out = (r["stdout"] or "") + (("\n[stderr] " + r["stderr"]) if r["stderr"] else "")
        return f"$ {suggestion['command']}\n退出码 {r['code']}\n{out.strip() or '（无输出）'}"
    def handle(self, line, confirm=False):
        line = (line or "").strip()
        if not line: return ""
        self.history.append("user", line)
        reply = self._dispatch(line, confirm)
        if reply: self.history.append("assistant", reply)
        return reply
    def _dispatch(self, line, confirm):
        if not line.startswith("/"):
            s = suggest_command(line)
            if s is None:
                return ("没听懂这个需求（离线规则映射，非大模型）。可试：跑测试 / git 状态 / "
                        "搜索 <词>，或 /help 看斜杠命令，/context 看项目。")
            return self.execute_suggestion(s, confirm=False)
        parts = line[1:].split(None, 1)
        cmd, arg = parts[0].lower(), (parts[1].strip() if len(parts) > 1 else "")
        if cmd in ("exit", "quit", "q"): self.should_exit = True; return "再见 🐶"
        if cmd == "help": return SLASH_HELP
        if cmd == "context": return format_context(collect_context(self.ws))
        if cmd == "tree": return self.ws.tree()
        if cmd == "git":
            ctx = collect_context(self.ws)
            return (f"分支 {ctx['branch']} · 未提交 {ctx['dirty_count']} 个 · {ctx['last_commit'] or '无提交'}"
                    if ctx["is_git"] else "非 git 仓库（或 git 不可用）")
        if cmd == "search":
            if not arg: return "用法：/search <词>"
            hits = self.ws.search(arg, limit=30)
            return "\n".join(f"{h.path}:{h.line} {h.text.strip()[:120]}" for h in hits) or f"没搜到「{arg}」"
        if cmd == "plan":
            return self.ws.plan(arg) if arg else "用法：/plan <任务>"
        if cmd == "suggest":
            s = suggest_command(arg)
            return self.execute_suggestion(s, confirm=False) if s else "没匹配到命令建议（试试：跑测试/git 状态/搜索 X）"
        if cmd == "run":
            s = suggest_command(arg)
            if s is None: return "没匹配到命令建议，未执行。"
            return self.execute_suggestion(s, confirm=confirm)
        if cmd == "history":
            n = int(arg) if arg.isdigit() else 20
            rows = self.history.load(n)
            return "\n".join(f"{r['t']} [{r['role']}] {r['text'][:120]}" for r in rows) or "暂无会话历史"
        if cmd == "mode":
            if not arg: return f"当前模式：{self.mode}（默认只读）"
            yes = arg.endswith("--yes"); mode = arg.replace("--yes", "").strip()
            return self.set_mode(mode, confirm=yes or confirm)
        return f"未知斜杠命令 /{cmd}，输入 /help 看列表。"

def run_repl(root=".", input_fn=input, print_fn=print):
    """交互终端助手。执行命令时逐条问 y/N；EOF/Ctrl-C 干净退出。"""
    a = TerminalAssistant(root)
    print_fn("🐶 小狗终端助手（只读默认，命令确认才执行；/help 看命令，/exit 退出）")
    print_fn(format_context(collect_context(a.ws)).splitlines()[0])
    while not a.should_exit:
        try: line = input_fn(f"[{a.mode}] > ")
        except (EOFError, KeyboardInterrupt):
            print_fn("\n再见 🐶"); break
        confirm = False
        if line.strip().startswith("/run "):
            s = suggest_command(line.strip()[5:])
            if s and s.get("command"):
                print_fn(f"建议：{s['command']}（{s['reason']}，风险 {s['risk']}）")
                try: confirm = input_fn("确认执行？[y/N] ").strip().lower() in ("y", "yes")
                except (EOFError, KeyboardInterrupt): break
        reply = a.handle(line, confirm=confirm)
        if reply: print_fn(reply)
    return 0
