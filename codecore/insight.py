"""影响面分析 / 健康检查 doctor / 密钥扫描（v1.4 新增）。

思路借鉴（只学机制、代码全自写，见 RESEARCH.md v1.4 追加）：
- impact-rs / Open Context Engine：改之前先看波及范围（直接引用、间接
  引用、相关测试），审批时心里有数；宁可多报同名引用并标注，不猜。
- claw-code / ai-harness-doctor 的 doctor：一条命令自检配置/规则/状态，
  给可粘贴的健康报告与修复建议，只读不改。
- leakferret / 密钥进聊天日志的研究：扫硬编码密钥只报位置与掩码预览，
  完整密钥绝不进报告/日志；.env 与会话日志单独提醒。
纯标准库、离线、确定性（无模型参与），诚实标注文本引用近似的边界。
"""
import os, re, sys
from pathlib import Path

from .core import VERSION, is_sensitive_path

# ---------------------------------------------------------------- 密钥扫描
_SECRET_PATTERNS = [
    ("OpenAI 风格密钥", re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b")),
    ("AWS Access Key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("GitHub Token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b"
                                  r"|\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("Slack Token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("私钥文件头", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")),
    ("带密码连接串", re.compile(
        r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis|amqp)://"
        r"[^/\s:@]+:([^/\s:@]{4,})@")),
    ("硬编码凭据赋值", re.compile(
        r"(?i)\b(?:api[_-]?key|access[_-]?token|auth[_-]?token|password|passwd|"
        r"secret(?:[_-]?key)?)\s*[:=]\s*['\"]([^'\"]{8,})['\"]")),
]
_PLACEHOLDER = re.compile(
    r"(?i)example|placeholder|your[-_ ]|changeme|dummy|fake|sample|"
    r"xxxx|123456|test[-_]?key|\$\{|os\.environ|getenv|<[^>]+>")


def _mask(value):
    v = value.strip()
    return (v[:4] + "…" + v[-2:]) if len(v) > 8 else "…"


def _is_testish(path):
    p = path.lower()
    return any(k in p for k in ("test", "fixture", "example", "sample", "mock"))


def scan_secrets(ws, limit=100):
    """扫索引文件里的疑似硬编码密钥 + .env 存在性 + 会话/工具日志。
    只返回位置/类型/掩码预览，完整密钥绝不出现在结果里。
    .env 只报存在与是否被 .gitignore 覆盖，不读其内容。"""
    findings = []

    def add(path, line, kind, preview, level):
        if len(findings) < limit:
            findings.append({"path": path, "line": line, "kind": kind,
                             "preview": preview, "level": level})

    for f in ws.index():
        try:
            text = ws.resolve(f.path).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for kind, pat in _SECRET_PATTERNS:
                m = pat.search(line)
                if not m:
                    continue
                value = m.group(1) if m.groups() and m.group(1) else m.group(0)
                if _PLACEHOLDER.search(value) or _PLACEHOLDER.search(line):
                    continue
                add(f.path, i, kind, _mask(value),
                    "疑似（测试/示例路径，请人工确认）" if _is_testish(f.path)
                    else "高风险")
                break  # 一行只报一次，避免重复刷屏
    # .env 类文件：不读内容，只提醒存在与忽略状态
    for name in sorted(os.listdir(ws.root)) if ws.root.is_dir() else []:
        if name == ".env" or name.startswith(".env."):
            covered = ws.is_ignored(name)
            add(name, 0, "环境变量文件（未读内容）",
                "已被忽略规则覆盖" if covered else "未被 .gitignore 覆盖，有误提交风险",
                "提醒" if covered else "高风险")
    # 会话/工具日志可能混入密钥（研究显示聊天日志是常见泄漏源）
    for logname in ("session.jsonl", "tool-log.jsonl"):
        p = ws.state / logname
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for kind, pat in _SECRET_PATTERNS[:5]:
                m = pat.search(line)
                if m and not _PLACEHOLDER.search(m.group(0)):
                    add(f".puppy-code/{logname}", i, f"日志中疑似{kind}",
                        _mask(m.group(0)), "高风险")
                    break
    return findings


def format_secrets(findings):
    if not findings:
        return ("✅ 密钥扫描：索引文件、.env 覆盖情况与会话日志中未发现疑似硬编码密钥。\n"
                "（规则扫描非全覆盖：变形/拼接/二进制里的密钥查不到，提交前仍建议人工核对。）")
    lines = [f"⚠ 密钥扫描发现 {len(findings)} 处疑似问题（只报位置与掩码，完整密钥不显示）："]
    for x in findings:
        loc = f"{x['path']}:{x['line']}" if x["line"] else x["path"]
        lines.append(f"  [{x['level']}] {loc} {x['kind']} 预览 {x['preview']}")
    lines.append("处置：真密钥请立即到服务商处轮换/吊销（删文件不等于失效），"
                 "改读环境变量，并把 .env/.puppy-code/ 写进 .gitignore。")
    return "\n".join(lines)


# ---------------------------------------------------------------- 影响面
_DEF_RE = re.compile(
    r"^\s*(?:async\s+def|def|class|function|func|fn|interface|type|struct|"
    r"enum|trait|impl)\s+([A-Za-z_]\w*)")


def _texts(ws):
    out = {}
    for f in ws.index():
        try:
            out[f.path] = ws.resolve(f.path).read_text(
                encoding="utf-8", errors="ignore")
        except OSError:
            out[f.path] = ""
    return out


def _refs_of(symbol, texts, exclude_paths=()):
    pat = re.compile(r"\b" + re.escape(symbol) + r"\b")
    refs = []
    for path, text in texts.items():
        if path in exclude_paths:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            if pat.search(line):
                refs.append({"path": path, "line": i, "text": line.strip()[:160]})
    return refs


def impact(ws, target, max_refs=60):
    """改一个符号/文件前的影响面：定义处、直接引用、间接引用（引用文件
    里定义的符号又被谁引用，近似二跳）、相关测试、风险等级与验证建议。
    文本引用近似：同名符号会多报（宁可多报并标注），动态调用/反射会漏报。"""
    target = (target or "").strip()
    if not target:
        raise ValueError("请给要分析的符号名或文件路径，如 impact greet / impact app.py")
    files = {f.path: f for f in ws.index()}
    texts = _texts(ws)
    is_file = target in files or ("/" in target or "\\" in target
                                  or Path(target).suffix in
                                  {".py", ".js", ".ts", ".go", ".rs", ".java"})
    symbols, definitions, exclude = [], [], set()
    if is_file:
        rel = target.replace("\\", "/")
        if rel not in files:
            raise ValueError(f"文件不在索引中（不存在/被忽略/敏感文件）：{target}")
        symbols = list(files[rel].symbols)
        exclude = {rel}
        for i, line in enumerate(texts[rel].splitlines(), 1):
            m = _DEF_RE.match(line)
            if m:
                definitions.append({"path": rel, "line": i, "symbol": m.group(1)})
        stem = Path(rel).stem
        import_refs = [r for r in _refs_of(stem, texts, exclude)
                        if re.search(r"\b(?:import|from|require|use)\b", r["text"])]
    else:
        if not re.fullmatch(r"[A-Za-z_]\w*", target):
            raise ValueError(f"符号名不合法：{target}（或改传文件路径）")
        symbols = [target]
        import_refs = []
        for path, text in texts.items():
            for i, line in enumerate(text.splitlines(), 1):
                m = _DEF_RE.match(line)
                if m and m.group(1) == target:
                    definitions.append({"path": path, "line": i, "symbol": target})
    direct = []
    for sym in symbols:
        for r in _refs_of(sym, texts, exclude):
            if any(d["path"] == r["path"] and d["line"] == r["line"]
                   for d in definitions):
                continue
            direct.append({**r, "symbol": sym})
    direct.sort(key=lambda r: (r["path"], r["line"]))
    direct_files = sorted({r["path"] for r in direct} |
                          {r["path"] for r in import_refs})
    test_files = [p for p in direct_files if _is_testish(p)]
    # 间接：直接引用文件里定义的符号（上限防爆炸），再找它们的外部引用
    indirect, seen_syms = [], set()
    for p in direct_files:
        if _is_testish(p):
            continue
        for sym in (files[p].symbols if p in files else [])[:8]:
            if sym in symbols or sym in seen_syms or len(sym) < 3:
                continue
            seen_syms.add(sym)
            for r in _refs_of(sym, texts, exclude | set(direct_files)):
                indirect.append({**r, "symbol": sym, "via": p})
                if len(indirect) >= max_refs:
                    break
    indirect_files = sorted({r["path"] for r in indirect})
    n_refs, n_files = len(direct) + len(import_refs), len(direct_files)
    sensitive = is_file and is_sensitive_path(target)
    if sensitive or n_refs > 30 or n_files > 8:
        risk = "high"
    elif n_refs > 8 or n_files > 3 or indirect_files:
        risk = "medium"
    else:
        risk = "low"
    verify = []
    if test_files:
        verify.append("先跑相关测试：" + ", ".join(test_files[:6]))
    if any(p.startswith("tests/") or "/tests/" in p or Path(p).name.startswith("test_")
           for p in files):
        verify.append("python -m unittest discover -s tests（白名单命令，run --yes 确认后跑）")
    if "package.json" in files:
        verify.append("npm test（run --yes 确认后跑）")
    if not verify:
        verify.append("未发现现成测试：建议先给目标符号补一个最小复现/回归测试再改")
    return {"target": target, "kind": "file" if is_file else "symbol",
            "symbols": symbols, "definitions": definitions,
            "direct": direct[:max_refs], "direct_total": len(direct),
            "import_refs": import_refs[:20], "direct_files": direct_files,
            "indirect": indirect[:max_refs], "indirect_files": indirect_files,
            "test_files": test_files, "risk": risk, "verify": verify,
            "note": "文本引用近似：同名符号会多报，动态调用/反射/字符串引用会漏报；"
                    "跨仓库消费者不在本机索引内，需人工确认。"}


def format_impact(r):
    lines = [f"影响面分析：{r['target']}（{'文件' if r['kind'] == 'file' else '符号'}）"
             f" 风险={r['risk']}"]
    if r["symbols"]:
        lines.append("涉及符号：" + ", ".join(r["symbols"][:20]))
    lines.append("定义处：" + (", ".join(
        f"{d['path']}:{d['line']}" for d in r["definitions"][:10])
        or "未找到定义（可能是外部/动态符号，引用仅供参考）"))
    lines.append(f"直接引用 {r['direct_total']} 处 / {len(r['direct_files'])} 文件"
                 + (f"，导入引用 {len(r['import_refs'])} 处" if r["import_refs"] else ""))
    for x in r["direct"][:30]:
        lines.append(f"  {x['path']}:{x['line']}  {x['text']}")
    if r["direct_total"] > 30:
        lines.append(f"  …还有 {r['direct_total'] - 30} 处直接引用")
    for x in r["import_refs"][:10]:
        lines.append(f"  [导入] {x['path']}:{x['line']}  {x['text']}")
    lines.append(f"间接引用（经引用文件里的符号，二跳近似）{len(r['indirect'])} 处"
                 f" / {len(r['indirect_files'])} 文件")
    for x in r["indirect"][:15]:
        lines.append(f"  {x['path']}:{x['line']} 经 {x['via']}::{x['symbol']}  {x['text']}")
    lines.append("相关测试：" + (", ".join(r["test_files"]) or "无直接引用目标的测试文件"))
    lines.append("验证建议：")
    lines += [f"  - {v}" for v in r["verify"]]
    lines.append(r["note"])
    return "\n".join(lines)


# ---------------------------------------------------------------- doctor
def doctor(ws):
    """只读健康检查：环境/索引/忽略规则/项目规则/端点/提案状态/密钥/
    测试入口。每项 ok/warn/fail + 修复建议，不改代码与配置。"""
    checks = []

    def add(name, status, detail, fix=""):
        checks.append({"name": name, "status": status,
                       "detail": detail, "fix": fix})

    add("运行环境", "ok",
        f"Python {sys.version.split()[0]}，小狗编程 v{VERSION}，纯标准库")
    files = ws.index()
    add("代码库索引", "ok" if files else "warn",
        f"{len(files)} 个文本文件（已尊重 .gitignore/.puppyignore，敏感文件不索引）",
        "" if files else "确认 --root 指向代码目录，或检查忽略规则是否误伤")
    is_git = (ws.root / ".git").exists()
    add("Git 仓库", "ok" if is_git else "warn",
        "是 git 仓库" if is_git else "不是 git 仓库（检查点回滚仍可用，但建议用 git 管版本）",
        "" if is_git else "git init 后先提交一版，改坏了有退路")
    for probe, label in ((".puppy-code/session.jsonl", "状态目录 .puppy-code/"),
                         (".env", ".env")):
        covered = ws.is_ignored(probe)
        add(f"忽略覆盖 {label}", "ok" if covered else "warn",
            "已被 .gitignore/.puppyignore 覆盖" if covered
            else "未被忽略规则覆盖，会话记录/密钥有误提交风险",
            "" if covered else f"在 .gitignore 加一行：{probe.split('/')[0]}/"
            if "/" in probe else "在 .gitignore 加一行：.env")
    rules = ws.project_rules()
    add("项目规则", "ok" if rules else "warn",
        "、".join(r["path"] for r in rules) if rules
        else "无 AGENTS.md/CLAUDE.md 等规则文件",
        "" if rules else "放一个 AGENTS.md 写构建/测试命令与约定，ask/plan 自动读")
    cfg = ws.config
    add("模型端点", "ok" if cfg.configured else "warn",
        f"{cfg.base_url} 模型 {cfg.model} key {cfg.masked()}" if cfg.configured
        else "未配置，ask 走离线规则模式（不假装 AI）",
        "" if cfg.configured else
        "可选：config set --base-url http://localhost:11434/v1 --model 模型名；"
        "配好后 endpoint test 验证连通（doctor 不联网）")
    pending = [p for p in ws.proposals() if p.status == "pending"]
    stale = []
    for p in pending:
        try:
            cur = ws.resolve(p.path).read_text(encoding="utf-8") \
                if ws.resolve(p.path).exists() else ""
        except OSError:
            cur = None
        if cur != p.old:
            stale.append(p.id)
    add("待确认提案", "warn" if stale else "ok",
        f"pending {len(pending)} 个" + (f"，其中 {len(stale)} 个已过期"
        f"（文件被改过，apply 会拒绝）：{', '.join(stale)}" if stale else ""),
        "过期提案 reject 后重新生成" if stale else "")
    findings = scan_secrets(ws)
    high = [f for f in findings if f["level"] == "高风险"]
    add("密钥扫描", "fail" if high else ("warn" if findings else "ok"),
        f"高风险 {len(high)} 处，全部疑似 {len(findings)} 处（secrets 命令看位置）"
        if findings else "未发现疑似硬编码密钥",
        "真密钥立即轮换并改读环境变量" if high else "")
    has_tests = any(_is_testish(f.path) for f in files)
    add("测试入口", "ok" if has_tests else "warn",
        "发现测试文件" if has_tests else "未发现测试文件，改完无自动验证",
        "" if has_tests else "补最小测试后用 run --yes -- python -m unittest 验证")
    summary = {s: sum(1 for c in checks if c["status"] == s)
               for s in ("ok", "warn", "fail")}
    return {"checks": checks, "summary": summary,
            "note": "doctor 只读检查（不改代码/配置、不联网）；"
                    "warn 多为可选优化，fail 请优先处理。"}


def format_doctor(r):
    icon = {"ok": "✅", "warn": "⚠", "fail": "⛔"}
    lines = ["小狗编程健康检查（doctor）"]
    for c in r["checks"]:
        lines.append(f"{icon[c['status']]} {c['name']}：{c['detail']}")
        if c["fix"]:
            lines.append(f"   建议：{c['fix']}")
    s = r["summary"]
    lines.append(f"汇总：✅{s['ok']} ⚠{s['warn']} ⛔{s['fail']}。{r['note']}")
    return "\n".join(lines)
