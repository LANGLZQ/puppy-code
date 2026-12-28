"""小狗编程核心：代码库索引/搜索/符号、编辑提案(diff)、沙箱、白名单命令、
OpenAI 兼容端点 + 离线规则模式、会话记录。纯标准库，无广告无会员。

安全模型（学 Claude Code/Cline 的确认制，学 Aider 的 SEARCH/REPLACE 思路，
均为思路借鉴、代码自写）：
- 所有文件路径必须落在工作区根目录内（resolve 后校验，防 ../ 与符号链接穿越）。
- 写文件只能经「提案 -> 看 diff -> 显式确认」；跑命令必须显式确认 + 白名单 + 超时。
- 没有配置模型端点时诚实提示，并提供离线规则模式（搜索/结构解释/计划草稿），
  绝不假装有 AI 在回答。
"""
import difflib, fnmatch, hashlib, json, os, re, shlex, subprocess, time, urllib.request, urllib.error
from collections import Counter
from dataclasses import dataclass, field, asdict
from pathlib import Path

VERSION = "1.4.0"
IGNORE_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv", "dist", "build",
               ".idea", ".vscode", ".puppy-code", ".pytest_cache", "target", ".next"}
TEXT_EXTS = {".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".c", ".h", ".cpp", ".hpp", ".cs",
             ".go", ".rs", ".rb", ".php", ".html", ".css", ".json", ".toml", ".yaml", ".yml",
             ".md", ".txt", ".sh", ".bat", ".ps1", ".sql", ".xml", ".ini", ".cfg", ".vue"}
LANG = {".py": "Python", ".js": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript",
        ".jsx": "JavaScript", ".java": "Java", ".c": "C", ".h": "C", ".cpp": "C++",
        ".cs": "C#", ".go": "Go", ".rs": "Rust", ".rb": "Ruby", ".php": "PHP",
        ".html": "HTML", ".css": "CSS", ".md": "Markdown", ".json": "JSON",
        ".toml": "TOML", ".yaml": "YAML", ".yml": "YAML", ".sh": "Shell", ".sql": "SQL"}
MAX_FILE = 1024 * 1024
SYMBOL_RE = re.compile(
    r"^\s*(?:async\s+def|def|class|function|func|fn|public\s+class|private\s+\w+\s+\w+|"
    r"const\s+\w+\s*=\s*(?:async\s*)?\()\s*([A-Za-z_][\w]*)", re.M)
# 命令白名单：程序 -> 允许的第一个子命令集合（None=任意参数但仍禁 shell 元字符）
ALLOWED_CMDS = {
    "python": None, "python3": None, "py": None,
    "git": {"status", "diff", "log", "branch", "show"},
    "ls": None, "dir": None, "echo": None, "pwd": None,
    "node": {"--version", "-v"}, "npm": {"test", "run"},
}
DANGEROUS = [";", "&", "|", ">", "<", "`", "$(", "\n", "&&", "||"]
_SENSITIVE_NAMES = re.compile(
    r"(?i)^(\.env(\..+)?|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?|"
    r"credentials?(\..+)?|secrets?(\..+)?|.*\.(pem|key|p12|pfx|keystore))$")
_SENSITIVE_DIRS = {".ssh", ".aws", ".gnupg"}


def is_sensitive_path(rel):
    """敏感文件判定（.env/私钥/凭据）：不索引、不进模型上下文、不经工具读。
    用户本人用 read 命令直读本地文件不受限（自己的文件自己看）。"""
    parts = [x for x in str(rel).replace("\\", "/").split("/") if x not in ("", ".")]
    if any(x in _SENSITIVE_DIRS for x in parts):
        return True
    return bool(parts) and bool(_SENSITIVE_NAMES.match(parts[-1]))


class SandboxError(PermissionError):
    pass


class NeedConfirm(PermissionError):
    pass


@dataclass
class FileInfo:
    path: str; size: int; lines: int; lang: str; symbols: list = field(default_factory=list)


@dataclass
class Hit:
    path: str; line: int; text: str


@dataclass
class Proposal:
    id: str; path: str; old: str; new: str; reason: str = ""; status: str = "pending"
    created: float = field(default_factory=time.time)

    @property
    def diff(self):
        return "".join(difflib.unified_diff(
            self.old.splitlines(keepends=True), self.new.splitlines(keepends=True),
            fromfile=f"a/{self.path}", tofile=f"b/{self.path}")) or "（无变化）"


@dataclass
class LLMConfig:
    base_url: str = ""          # 如 http://localhost:11434/v1 （Ollama）或 https://api.openai.com/v1
    model: str = ""
    api_key: str = ""           # 只存本机配置文件，不进会话记录、不回显全量

    @property
    def configured(self):
        return bool(self.base_url.strip() and self.model.strip())

    def masked(self):
        k = self.api_key
        return (k[:3] + "***" + k[-2:]) if len(k) > 6 else ("***" if k else "（无）")


def config_path():
    home = os.environ.get("PUPPY_CODE_HOME") or str(Path.home() / ".puppy-code")
    return Path(home) / "config.json"


def load_config():
    p = config_path()
    if p.exists():
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            return LLMConfig(d.get("base_url", ""), d.get("model", ""), d.get("api_key", ""))
        except Exception:
            pass
    # 环境变量兜底（方便本地端点）
    return LLMConfig(os.environ.get("PUPPY_CODE_BASE_URL", ""),
                     os.environ.get("PUPPY_CODE_MODEL", ""),
                     os.environ.get("PUPPY_CODE_API_KEY", ""))


def save_config(cfg):
    p = config_path(); p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(asdict(cfg), ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass
    return p


class Workspace:
    """一个代码库工作区。state 存在 <root>/.puppy-code/（提案/检查点/会话）。"""

    def __init__(self, root="."):
        self.root = Path(root).expanduser().resolve()
        if not self.root.is_dir():
            raise ValueError(f"工作区不是目录：{root}")
        self.state = self.root / ".puppy-code"
        self._index = None
        self.config = load_config()

    # ---------- 沙箱 ----------
    def resolve(self, rel):
        """把相对路径解析到工作区内；穿越/绝对路径外逃一律拒绝。"""
        p = (self.root / rel).resolve() if not Path(rel).is_absolute() else Path(rel).resolve()
        if p != self.root and self.root not in p.parents:
            raise SandboxError(f"路径越出工作区，已拒绝：{rel}")
        return p

    def rel(self, p):
        return str(Path(p).resolve().relative_to(self.root)).replace(os.sep, "/")

    # ---------- 忽略规则（.gitignore/.puppyignore 子集，v1.4） ----------
    def _ignore_rules(self):
        """读根目录 .gitignore + .puppyignore（学 Cursor .cursorignore/
        gitignore 尊重习惯，自写子集）：支持注释、!取反、目录/、/锚定、
        * 与 ** 通配、裸名匹配任意层级。嵌套目录的 .gitignore 不读（明说）。"""
        rules = []
        for name in (".gitignore", ".puppyignore"):
            p = self.root / name
            try:
                if p.is_symlink() or not p.is_file():
                    continue
                lines = p.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue
            for raw in lines:
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                neg = line.startswith("!")
                pat = line[1:].strip() if neg else line
                if pat:
                    rules.append((neg, pat))
        return rules

    def is_ignored(self, rel):
        rel = str(rel).replace(os.sep, "/").strip("/")
        if not rel:
            return False
        ignored = False
        for neg, pat in self._ignore_rules():
            p = pat.strip()
            dir_only = p.endswith("/")
            p = p.strip("/")
            if not p:
                continue
            anchored = "/" in p
            candidates = [rel] if anchored else \
                ["/".join(rel.split("/")[i:]) for i in range(len(rel.split("/")))]
            hit = False
            for cand in candidates:
                if fnmatch.fnmatch(cand, p) or fnmatch.fnmatch(cand, p + "/**") \
                        or cand == p or cand.startswith(p + "/"):
                    hit = True
                    break
                if not dir_only and fnmatch.fnmatch(Path(cand).name, p):
                    hit = True
                    break
            if hit:
                ignored = not neg
        return ignored

    # ---------- 索引 / 文件树 ----------
    def index(self, refresh=False):
        if self._index is not None and not refresh:
            return self._index
        files = []
        for dirpath, dirs, names in os.walk(self.root):
            base = Path(dirpath)
            dirs[:] = [d for d in dirs if d not in IGNORE_DIRS
                       and not d.startswith(".git")
                       and not self.is_ignored(self.rel(base / d))]
            for name in sorted(names):
                p = Path(dirpath) / name
                if is_sensitive_path(self.rel(p)) or self.is_ignored(self.rel(p)):
                    continue  # 敏感/被忽略文件不进索引，也就不进搜索与模型上下文
                if p.suffix.lower() not in TEXT_EXTS and name not in ("README", "LICENSE", "Makefile"):
                    continue
                try:
                    if p.is_symlink() or p.stat().st_size > MAX_FILE:
                        continue
                    text = p.read_text(encoding="utf-8", errors="strict")
                except (OSError, UnicodeDecodeError):
                    continue
                files.append(FileInfo(self.rel(p), p.stat().st_size, len(text.splitlines()),
                                      LANG.get(p.suffix.lower(), "文本"),
                                      SYMBOL_RE.findall(text)[:50]))
        self._index = files
        self._log("index", f"{len(files)} 个文件")
        return files

    def tree(self, max_depth=4):
        lines = [self.root.name + "/"]
        def walk(d, prefix, depth):
            if depth > max_depth:
                return
            try:
                entries = sorted(d.iterdir(), key=lambda x: (x.is_file(), x.name.lower()))
            except OSError:
                return
            entries = [e for e in entries if e.name not in IGNORE_DIRS
                           and not self.is_ignored(self.rel(e))]
            for i, e in enumerate(entries):
                last = i == len(entries) - 1
                lines.append(prefix + ("└── " if last else "├── ") + e.name + ("/" if e.is_dir() else ""))
                if e.is_dir() and not e.is_symlink():
                    walk(e, prefix + ("    " if last else "│   "), depth + 1)
        walk(self.root, "", 1)
        return "\n".join(lines)

    # ---------- 搜索 / 读文件 ----------
    def search(self, query, regex=False, limit=100):
        if not query:
            return []
        try:
            pat = re.compile(query if regex else re.escape(query), re.I)
        except re.error as e:
            raise ValueError(f"正则不合法：{e}（不用正则可去掉 --regex）") from e
        hits = []
        for f in self.index():
            try:
                text = self.resolve(f.path).read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if pat.search(line):
                    hits.append(Hit(f.path, i, line.strip()[:200]))
                    if len(hits) >= limit:
                        return hits
        return hits

    def search_symbol(self, name):
        out = []
        for f in self.index():
            for s in f.symbols:
                if name.lower() in s.lower():
                    out.append((f.path, s))
        return out

    def read_file(self, rel, start=1, end=None):
        p = self.resolve(rel)
        if not p.is_file():
            raise FileNotFoundError(f"文件不存在：{rel}")
        if p.stat().st_size > MAX_FILE:
            raise ValueError("文件过大（>1MB），拒绝读取")
        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        end = end or len(lines)
        return "\n".join(f"{i:>5}  {lines[i-1]}" for i in range(max(1, start), min(end, len(lines)) + 1))

    def explain(self):
        files = self.index()
        langs = Counter(f.lang for f in files)
        total_lines = sum(f.lines for f in files)
        entries = [f.path for f in files if Path(f.path).name in
                   ("main.py", "app.py", "index.js", "index.html", "main.go", "main.rs")]
        top = sorted(files, key=lambda f: -f.lines)[:5]
        syms = sum(len(f.symbols) for f in files)
        out = [f"代码库：{self.root}（离线规则分析，非 AI 生成）",
               f"文本文件 {len(files)} 个，共约 {total_lines} 行，识别符号 {syms} 个",
               "语言分布：" + (", ".join(f"{k}×{v}" for k, v in langs.most_common()) or "无"),
               "疑似入口：" + (", ".join(entries) or "未发现常见入口文件"),
               "最大文件：" + (", ".join(f"{f.path}({f.lines}行)" for f in top) or "无"),
               "", self.tree()]
        return "\n".join(out)

    def plan(self, task):
        """离线计划草稿：按任务关键词找相关文件，列出建议步骤（不改任何文件）。"""
        words = [w for w in re.findall(r"[A-Za-z_]{3,}|[\u4e00-\u9fff]{2,}", task)][:6]
        related = []
        for w in words:
            for h in self.search(w, limit=5):
                if h.path not in related:
                    related.append(h.path)
        rules = self.project_rules()
        steps = [f"任务：{task}", "模式：计划（只读，不改文件）",
                 "项目规则：" + (", ".join(r["path"] for r in rules)
                                 or "无 AGENTS.md/CLAUDE.md 等规则文件"),
                 f"关键词：{', '.join(words) or '无'}",
                 "可能相关文件：" + (", ".join(related[:10]) or "未搜到，建议先 index/search 摸清结构"),
                 "建议步骤：1) 读相关文件确认现状 2) 生成编辑提案并看 diff 3) 你确认后写入"
                 " 4) 跑白名单测试命令验证 5) 失败可用 undo 回滚到检查点"]
        if not self.config.configured:
            steps.append("提示：未配置模型端点，这是离线规则计划；配置后 ask 可让模型细化。")
        self._log("plan", task[:200])
        return "\n".join(steps)

    # ---------- 编辑提案（写文件唯一通道） ----------
    def _proposals_file(self):
        return self.state / "proposals.json"

    def _load_proposals(self):
        p = self._proposals_file()
        if p.exists():
            try:
                return [Proposal(**d) for d in json.loads(p.read_text(encoding="utf-8"))]
            except Exception:
                return []
        return []

    def _save_proposals(self, props):
        self.state.mkdir(exist_ok=True)
        self._proposals_file().write_text(
            json.dumps([asdict(x) for x in props], ensure_ascii=False, indent=2), encoding="utf-8")

    def propose_replace(self, rel, search, replace, reason=""):
        if search == replace:
            raise ValueError("替换前后内容相同，无需生成提案")
        p = self.resolve(rel)
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        if search not in old:
            raise ValueError(f"要替换的原文在 {rel} 中找不到，提案未生成")
        if old.count(search) > 1:
            raise ValueError(f"原文在 {rel} 中出现 {old.count(search)} 次，不唯一，请给更长上下文")
        return self._add_proposal(rel, old, old.replace(search, replace, 1), reason)

    def propose_write(self, rel, content, reason=""):
        p = self.resolve(rel)
        old = p.read_text(encoding="utf-8") if p.exists() else ""
        if old == content:
            raise ValueError("新内容与现有文件相同，无需生成提案")
        return self._add_proposal(rel, old, content, reason)

    def _add_proposal(self, rel, old, new, reason):
        pid = hashlib.sha1(f"{rel}{time.time()}{new[:80]}".encode()).hexdigest()[:8]
        prop = Proposal(pid, self.rel(self.resolve(rel)), old, new, reason)
        props = self._load_proposals(); props.append(prop); self._save_proposals(props)
        self._log("propose", f"{pid} {prop.path} {reason}"[:200])
        return prop

    def proposals(self):
        return self._load_proposals()

    def apply_proposal(self, pid, confirmed=False):
        if not confirmed:
            raise NeedConfirm("写文件是重要操作：请先看 diff，再显式确认（CLI 加 --yes，GUI 点确认）")
        props = self._load_proposals()
        prop = next((x for x in props if x.id == pid), None)
        if not prop:
            raise KeyError(f"提案不存在：{pid}")
        if prop.status != "pending":
            raise ValueError(f"提案 {pid} 状态是 {prop.status}，不能重复应用")
        p = self.resolve(prop.path)
        current = p.read_text(encoding="utf-8") if p.exists() else ""
        if current != prop.old:
            raise ValueError("文件在提案生成后已被改动，为防覆盖已拒绝；请重新生成提案")
        # 检查点：写入前备份（学 Cline checkpoints 的思路，本地文件实现）
        ck = self.state / "checkpoints"; ck.mkdir(parents=True, exist_ok=True)
        (ck / f"{pid}.bak").write_text(prop.old, encoding="utf-8")
        (ck / "last.json").write_text(json.dumps({"id": pid, "path": prop.path}), encoding="utf-8")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(prop.new, encoding="utf-8")
        prop.status = "applied"; self._save_proposals(props); self._index = None
        self._log("apply", f"{pid} {prop.path}")
        return prop

    def reject_proposal(self, pid):
        props = self._load_proposals()
        prop = next((x for x in props if x.id == pid), None)
        if not prop:
            raise KeyError(f"提案不存在：{pid}")
        prop.status = "rejected"; self._save_proposals(props)
        self._log("reject", pid)
        return prop

    def undo_last(self, confirmed=False):
        if not confirmed:
            raise NeedConfirm("回滚会写文件：请显式确认（CLI 加 --yes）")
        last = self.state / "checkpoints" / "last.json"
        if not last.exists():
            raise ValueError("没有可回滚的检查点")
        d = json.loads(last.read_text(encoding="utf-8"))
        if d.get("batch"):  # 批量检查点：整批一起回滚
            restored = []
            for entry in reversed(d["batch"]):
                bak = (self.state / "checkpoints"
                       / f"{entry['id']}.bak").read_text(encoding="utf-8")
                p = self.resolve(entry["path"])
                if bak == "" and p.exists():
                    p.unlink()
                else:
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(bak, encoding="utf-8")
                restored.append(entry["path"])
            last.unlink(); self._index = None
            self._log("undo-batch", ", ".join(restored))
            return ", ".join(restored)
        bak = (self.state / "checkpoints" / f"{d['id']}.bak").read_text(encoding="utf-8")
        p = self.resolve(d["path"])
        if bak == "" and p.exists():
            p.unlink()  # 原本不存在的新文件，回滚即删除
        else:
            p.write_text(bak, encoding="utf-8")
        last.unlink(); self._index = None
        self._log("undo", f"{d['id']} {d['path']}")
        return d["path"]

    def apply_batch(self, pids, confirmed=False):
        """多文件提案批量确认：先整批校验（全 pending、路径不重复、文件未被
        改动），任一不过整批拒绝不写任何文件；通过后整批检查点再写入，
        undo 整批回滚。学 Cursor 多文件逐个审 + 批量接受，确认制不变。"""
        if not confirmed:
            raise NeedConfirm("批量写文件是重要操作：请先逐个看 diff，"
                              "再显式确认（CLI 加 --yes）")
        pids = list(dict.fromkeys(pids))
        if not pids:
            raise ValueError("没有给提案 id")
        props = self._load_proposals()
        by_id = {x.id: x for x in props}
        chosen = []
        for pid in pids:
            prop = by_id.get(pid)
            if not prop:
                raise KeyError(f"提案不存在：{pid}")
            if prop.status != "pending":
                raise ValueError(f"提案 {pid} 状态是 {prop.status}，整批已拒绝")
            chosen.append(prop)
        paths = [x.path for x in chosen]
        if len(set(paths)) != len(paths):
            raise ValueError("同一文件有多个提案在同一批里，顺序依赖易冲突，"
                             "请分批逐个应用；整批已拒绝，未写任何文件")
        for prop in chosen:  # 先全校验，再写任何一个
            p = self.resolve(prop.path)
            current = p.read_text(encoding="utf-8") if p.exists() else ""
            if current != prop.old:
                raise ValueError(f"{prop.path} 在提案生成后已被改动，"
                                 "整批已拒绝，未写任何文件；请重新生成提案")
        ck = self.state / "checkpoints"; ck.mkdir(parents=True, exist_ok=True)
        for prop in chosen:
            (ck / f"{prop.id}.bak").write_text(prop.old, encoding="utf-8")
        (ck / "last.json").write_text(json.dumps(
            {"batch": [{"id": x.id, "path": x.path} for x in chosen]},
            ensure_ascii=False), encoding="utf-8")
        for prop in chosen:
            p = self.resolve(prop.path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(prop.new, encoding="utf-8")
            prop.status = "applied"
        self._save_proposals(props); self._index = None
        self._log("apply-batch", ", ".join(paths))
        return chosen

    # ---------- 项目规则 / 仓库地图（v1.2） ----------
    RULE_FILES = ("AGENTS.md", "CLAUDE.md", "CONVENTIONS.md",
                  ".puppy-code/rules.md", ".github/muse-instructions.md")

    def project_rules(self, max_chars_each=8000):
        """读仓库自带规则文件（AGENTS.md 开放标准 / CLAUDE.md / CONVENTIONS /
        Copilot instructions / .cursor/rules/*.mdc）。只读、限长、跳符号链接，
        规则是用户仓库的约定，ask/plan 时注入上下文。"""
        found = []
        candidates = [self.root / name for name in self.RULE_FILES]
        cursor_rules = self.root / ".cursor" / "rules"
        if cursor_rules.is_dir() and not cursor_rules.is_symlink():
            candidates += sorted(cursor_rules.glob("*.mdc"))
            candidates += sorted(cursor_rules.glob("*.md"))
        for p in candidates:
            try:
                if p.is_symlink() or not p.is_file() or p.stat().st_size > MAX_FILE:
                    continue
                text = p.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            truncated = len(text) > max_chars_each
            found.append({"path": self.rel(p), "chars": len(text),
                          "truncated": truncated,
                          "text": text[:max_chars_each]})
        return found

    def rules_text(self, max_chars=6000):
        parts, used = [], 0
        for r in self.project_rules():
            chunk = f"[{r['path']}]\n{r['text']}"
            if used + len(chunk) > max_chars:
                chunk = chunk[:max(0, max_chars - used)]
            if chunk.strip():
                parts.append(chunk)
                used += len(chunk)
            if used >= max_chars:
                break
        return "\n\n".join(parts)

    def repo_map(self, max_chars=4000, focus=""):
        """仓库地图（学 Aider repo map 的预算内结构图，自写简化版）：
        符号定义 + 跨文件引用次数排序，focus 词命中的文件加权。
        不是 tree-sitter/PageRank，诚实标注为引用计数近似。"""
        files = self.index()
        texts = {}
        for f in files:
            try:
                texts[f.path] = self.resolve(f.path).read_text(
                    encoding="utf-8", errors="ignore")
            except OSError:
                texts[f.path] = ""
        focus_words = {w.lower() for w in
                       re.findall(r"[A-Za-z_]{3,}", focus or "")}
        rows = []
        for f in files:
            refs = 0
            for sym in f.symbols:
                pat = re.compile(r"\b" + re.escape(sym) + r"\b")
                refs += sum(len(pat.findall(t)) for path, t in texts.items()
                            if path != f.path)
            boost = 20 if any(w in f.path.lower() or
                              any(w == s.lower() for s in f.symbols)
                              for w in focus_words) else 0
            rows.append((refs + boost, refs, f))
        rows.sort(key=lambda x: (-x[0], x[2].path))
        lines = [f"仓库地图（{len(files)} 文件，按符号跨文件引用热度排序，"
                 "引用计数近似非 PageRank）"]
        for _score, refs, f in rows:
            syms = ", ".join(f.symbols[:12]) or "-"
            line = f"{f.path} [{f.lang} {f.lines}行 引用{refs}] {syms}"
            if sum(len(x) + 1 for x in lines) + len(line) > max_chars:
                lines.append(f"…（预算 {max_chars} 字已满，余下文件略）")
                break
            lines.append(line)
        return "\n".join(lines)

    # ---------- 命令（白名单 + 确认 + 超时，无 shell） ----------
    def check_command(self, cmd):
        if any(t in cmd for t in DANGEROUS):
            raise SandboxError("命令含 shell 元字符（; & | > < ` $() 等），已拒绝")
        parts = [p.strip('"').strip("'") for p in shlex.split(cmd, posix=False)]
        if not parts:
            raise ValueError("空命令")
        prog = parts[0].replace("\\", "/").rstrip("/").split("/")[-1].lower().removesuffix(".exe")
        if prog not in ALLOWED_CMDS:
            raise SandboxError(f"程序不在白名单：{prog}（允许：{', '.join(sorted(ALLOWED_CMDS))}）")
        allowed_sub = ALLOWED_CMDS[prog]
        if allowed_sub is not None and (len(parts) < 2 or parts[1] not in allowed_sub):
            raise SandboxError(f"{prog} 只允许子命令：{', '.join(sorted(allowed_sub))}")
        if prog in ("python", "python3", "py") and "-m" in parts:
            mod = parts[parts.index("-m") + 1] if parts.index("-m") + 1 < len(parts) else ""
            if mod in ("pip", "ensurepip", "venv"):
                raise SandboxError(f"python -m {mod} 安装/建环境已拒绝；"
                                   "依赖安装请你自己在终端确认执行")
        if prog in ("python", "python3", "py") and "-c" in parts:
            raise SandboxError("python -c 任意代码已拒绝；请把代码写成文件再跑，或用 -m unittest 等")
        return parts

    def run_command(self, cmd, confirmed=False, timeout=30):
        if not confirmed:
            raise NeedConfirm("跑命令是重要操作：请显式确认（CLI 加 --yes，GUI 点确认）")
        parts = self.check_command(cmd)
        timeout = max(1, min(int(timeout), 120))
        self._log("run", cmd[:200])
        try:
            r = subprocess.run(parts, cwd=self.root, capture_output=True, text=True,
                               timeout=timeout, shell=False)
            return {"code": r.returncode, "stdout": r.stdout[-8000:], "stderr": r.stderr[-4000:],
                    "timeout": False}
        except subprocess.TimeoutExpired as e:
            return {"code": -1, "stdout": (e.stdout or b"").decode(errors="ignore")[-8000:]
                    if isinstance(e.stdout, bytes) else (e.stdout or ""),
                    "stderr": f"超时（{timeout}s）已终止", "timeout": True}
        except FileNotFoundError:
            return {"code": -1, "stdout": "", "stderr": f"找不到程序：{parts[0]}", "timeout": False}

    # ---------- 模型（OpenAI 兼容）/ 离线 ----------
    def ask(self, question, context_files=()):
        """有端点走模型；没有则诚实提示 + 离线规则回答。返回 (文本, 是否模型回答)。"""
        self._log("ask", question[:200])
        if not self.config.configured:
            return (self._offline_answer(question),
                    False)
        ctx = [self.explain()[:3000]]
        rules_text = self.rules_text(4000)
        if rules_text:
            ctx.append("--- 项目规则（用户仓库自带，须遵守） ---\n" + rules_text)
        ctx.append("--- 仓库地图（按引用热度） ---\n"
                   + self.repo_map(2000, focus=question))
        blocked = []
        for rel in list(context_files)[:5]:
            if is_sensitive_path(rel):
                blocked.append(rel)  # .env/私钥绝不发给模型
                continue
            try:
                ctx.append(f"--- {rel} ---\n" + self.resolve(rel).read_text(
                    encoding="utf-8", errors="ignore")[:6000])
            except Exception:
                pass
        # 关键词检索补充上下文
        for w in re.findall(r"[A-Za-z_]{3,}", question)[:3]:
            for h in self.search(w, limit=3):
                ctx.append(f"命中 {h.path}:{h.line} {h.text}")
        messages = [
            {"role": "system", "content": "你是小狗编程的编程助手。基于给出的代码库上下文回答，"
             "不确定就说不确定。如需改代码，用格式：\nFILE: 相对路径\n<<<<<<< SEARCH\n原文\n"
             "=======\n新文\n>>>>>>> REPLACE\n提案会被生成 diff 等用户确认，不会直接写入。"},
            {"role": "user", "content": "\n".join(ctx) + f"\n\n问题：{question}"}]
        text = self._chat(messages)
        if blocked:
            text += ("\n\n⛔ 敏感文件已拦截、未发给模型：" + ", ".join(blocked))
        props = self.parse_edit_blocks(text)
        if props:
            text += "\n\n已生成编辑提案（未写入，看 diff 后确认应用）：\n" + "\n".join(
                f"- {p.id} {p.path}" for p in props)
        return text, True

    def _chat(self, messages, timeout=60):
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        body = json.dumps({"model": self.config.model, "messages": messages,
                           "temperature": 0.2}).encode()
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json",
            **({"Authorization": f"Bearer {self.config.api_key}"} if self.config.api_key else {})})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                d = json.loads(r.read().decode())
            return d["choices"][0]["message"]["content"]
        except urllib.error.URLError as e:
            raise ConnectionError(f"连不上模型端点 {self.config.base_url}：{e}。"
                                  "请确认本地服务（如 Ollama/LM Studio）已启动。") from e
        except (KeyError, IndexError, json.JSONDecodeError) as e:
            raise ConnectionError(f"端点返回格式不符合 OpenAI 兼容协议：{e}") from e

    def parse_edit_blocks(self, text):
        """解析模型回复里的 FILE/SEARCH/REPLACE 块为提案（不直接写）。"""
        props = []
        pattern = re.compile(
            r"FILE:\s*(.+?)\n<<<<<<< SEARCH\n(.*?)\n=======\n(.*?)\n>>>>>>> REPLACE", re.S)
        for path, search, replace in pattern.findall(text):
            try:
                props.append(self.propose_replace(path.strip(), search, replace, "模型提案"))
            except Exception:
                continue  # 原文对不上就跳过，绝不硬写
        return props

    def _offline_answer(self, question):
        words = re.findall(r"[A-Za-z_]{3,}|[\u4e00-\u9fff]{2,}", question)
        lines = ["⚠ 未配置模型端点：以下不是 AI 回答，是离线规则模式的结果。",
                 "配置方法：python puppy_code.py config set --base-url http://localhost:11434/v1 "
                 "--model 你的模型名（Ollama/LM Studio/任意 OpenAI 兼容端点）", ""]
        found = False
        for w in words[:5]:
            hits = self.search(w, limit=8)
            if hits:
                found = True
                lines.append(f"「{w}」命中 {len(hits)} 处：")
                lines += [f"  {h.path}:{h.line}  {h.text}" for h in hits]
            syms = self.search_symbol(w)
            if syms:
                found = True
                lines.append(f"符号含「{w}」：" + ", ".join(f"{p}::{s}" for p, s in syms[:8]))
        if not found:
            lines.append("离线搜索没找到相关内容。下面是代码库结构，可先摸清再提问：")
            lines.append(self.explain())
        return "\n".join(lines)

    # ---------- 会话记录 ----------
    def _log(self, kind, detail):
        try:
            self.state.mkdir(exist_ok=True)
            with open(self.state / "session.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "kind": kind, "detail": detail}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def history(self, limit=50):
        p = self.state / "session.jsonl"
        if not p.exists():
            return []
        rows = []
        for line in p.read_text(encoding="utf-8", errors="ignore").splitlines()[-limit:]:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows
