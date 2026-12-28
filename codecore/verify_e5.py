"""助手五 E5：doctor 自检 + 受影响测试定位 + 验证反馈环（独立模块）。

学 Aider 的 lint/test 反馈环、OpenCode 的诊断回喂、claw-code 的 doctor
自检思路，代码全自写、纯标准库。诚实标注：语法检查是 ast/compile 内存
检查（非 LSP/类型检查）；跑测试仍须显式确认（--yes），命令固定为
python -m unittest，不拼用户 shell 字符串；失败摘录只截取关键行供回喂，
不自动改代码、不自动重试修复。
"""
import ast, re, shutil, subprocess, sys, time
from pathlib import Path

_SKIP = {".git", "node_modules", "__pycache__", ".puppy-code", ".venv", "venv"}
_SECRET_RE = re.compile(
    r"(?i)(api[_-]?key|secret|password|token)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
    r"|sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{16,}")
_RULE_FILES = ["AGENTS.md", "CLAUDE.md", "CONVENTIONS.md",
               ".github/muse-instructions.md"]


def _rel(root, p):
    """相对路径一律 / 分隔展示：Windows 上 str(Path) 是反斜杠，
    对外口径（tests 清单/报告）须三平台一致。"""
    return p.relative_to(root).as_posix()


def _walk(root):
    root = Path(root).resolve()
    for p in sorted(root.rglob("*")):
        if any(part in _SKIP for part in p.relative_to(root).parts):
            continue
        if p.is_file():
            yield p


def syntax_errors(root, paths=None):
    """内存编译检查 .py 语法，不写 .pyc。返回 [{path,line,message}]。"""
    root = Path(root).resolve()
    files = [root / p for p in paths] if paths else \
        [p for p in _walk(root) if p.suffix == ".py"]
    errors = []
    for p in files:
        if p.suffix != ".py" or not p.is_file():
            continue
        try:
            ast.parse(p.read_text(encoding="utf-8", errors="replace"),
                      filename=str(p))
        except SyntaxError as e:
            errors.append({"path": _rel(root, p) if root in p.parents else str(p),
                           "line": e.lineno or 0, "message": e.msg})
    return errors


def doctor(root):
    """环境/仓库自检（只读）：python/git/规则文件/测试/语法/疑似密钥/大文件。"""
    root = Path(root).resolve()
    if not root.is_dir():
        raise ValueError(f"目录不存在: {root}")
    files = list(_walk(root))
    py_files = [p for p in files if p.suffix == ".py"]
    test_files = [p for p in files if p.name.startswith("test_") and p.suffix == ".py"]
    secrets, large = [], []
    for p in files:
        rel = _rel(root, p)
        if p.stat().st_size > 1024 * 1024:
            large.append({"path": rel, "bytes": p.stat().st_size})
        if not p.name.startswith("test_") and p.suffix in (".py", ".js", ".ts", ".json", ".md", ".txt", ".toml", ".yaml", ".yml") \
                and p.stat().st_size <= 512 * 1024:
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                if _SECRET_RE.search(line):
                    secrets.append({"path": rel, "line": i})  # 只报位置，绝不回显内容
                    break
    rules = [r for r in _RULE_FILES if (root / r).is_file()]
    errs = syntax_errors(root)
    checks = [
        {"name": "python", "ok": sys.version_info >= (3, 9),
         "detail": sys.version.split()[0]},
        {"name": "git", "ok": shutil.which("git") is not None,
         "detail": "已安装" if shutil.which("git") else "未找到 git（可选）"},
        {"name": "git_repo", "ok": (root / ".git").exists(),
         "detail": "是 git 仓库" if (root / ".git").exists() else "非 git 仓库"},
        {"name": "project_rules", "ok": bool(rules),
         "detail": "、".join(rules) or "无 AGENTS.md 等规则文件（建议补）"},
        {"name": "tests_present", "ok": bool(test_files),
         "detail": f"{len(test_files)} 个 test_*.py"},
        {"name": "syntax", "ok": not errs,
         "detail": f"{len(py_files)} 个 .py，语法错误 {len(errs)} 处"},
        {"name": "secret_scan", "ok": not secrets,
         "detail": f"疑似硬编码密钥 {len(secrets)} 处（只报位置，测试夹具已排除）"},
    ]
    return {"root": str(root), "file_count": len(files),
            "py_count": len(py_files), "test_count": len(test_files),
            "checks": checks, "syntax_errors": errs[:20],
            "secret_locations": secrets[:20], "large_files": large[:20],
            "healthy": all(c["ok"] for c in checks
                           if c["name"] in ("python", "syntax", "secret_scan"))}


def impacted_tests(root, changed):
    """按文件名/引用启发式定位受影响测试（近似，非覆盖率分析，明说）。"""
    root = Path(root).resolve()
    tests = [p for p in _walk(root)
             if p.name.startswith("test_") and p.suffix == ".py"]
    if not changed:
        return {"tests": [_rel(root, p) for p in tests],
                "reason": "未指定改动文件，建议跑全部测试", "approximate": True}
    picked, reasons = {}, []
    for rel in changed:
        stem = Path(rel).stem
        if Path(rel).name.startswith("test_"):
            picked[str(rel).replace("\\", "/")] = "改动本身就是测试文件"; continue
        hit = False
        for t in tests:
            trel = _rel(root, t)
            if stem and (stem in t.stem or
                         stem in t.read_text(encoding="utf-8", errors="ignore")):
                picked[trel] = f"测试名/内容引用了 {stem}"; hit = True
        if not hit:
            reasons.append(f"{rel} 未定位到对应测试")
    if not picked:
        return {"tests": [_rel(root, p) for p in tests],
                "reason": "；".join(reasons) + "，兜底跑全部测试",
                "approximate": True}
    return {"tests": sorted(picked), "reason": "；".join(
        f"{k}: {v}" for k, v in sorted(picked.items())), "approximate": True}


def verification_plan(root, changed=None):
    impact = impacted_tests(root, changed or [])
    if impact["tests"]:
        commands = [[sys.executable, "-m", "unittest", "discover",
                     "-s", str(Path(t).parent), "-p", Path(t).name, "-v"]
                    for t in impact["tests"]]
    else:
        commands = [[sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"]]
    return {"impact": impact, "syntax_check": "ast 内存语法检查（只读）",
            "commands": commands,
            "note": "计划只读；真跑须 --yes 确认，命令固定 unittest 不拼 shell"}


def run_verification(root, changed=None, confirmed=False, timeout=120):
    """确认后真跑：先语法检查，再跑受影响测试目录，摘录失败行供回喂。"""
    if not confirmed:
        raise PermissionError("跑测试须显式确认（--yes），未确认不执行")
    root = Path(root).resolve()
    timeout = max(5, min(int(timeout), 600))
    started = time.time()
    errs = syntax_errors(root, changed or None)
    plan = verification_plan(root, changed)
    runs = []
    for cmd in plan["commands"]:
        try:
            proc = subprocess.run(cmd, cwd=root, capture_output=True,
                                  text=True, timeout=timeout)
            out = (proc.stdout or "") + (proc.stderr or "")
            rc = proc.returncode
        except subprocess.TimeoutExpired as e:
            out = ((e.stdout or b"").decode("utf-8", "ignore")
                   if isinstance(e.stdout, bytes) else (e.stdout or ""))
            rc = -1
            out += f"\n超时（{timeout}s）已终止"
        m = re.search(r"Ran (\d+) tests?", out)
        fail_lines = [ln for ln in out.splitlines()
                      if ln.startswith(("FAIL:", "ERROR:", "FAILED", "AssertionError"))
                      or "SyntaxError" in ln][:20]
        runs.append({"command": " ".join(cmd), "returncode": rc,
                     "tests_ran": int(m.group(1)) if m else 0,
                     "ok": rc == 0, "failure_excerpt": fail_lines,
                     "tail": "\n".join(out.splitlines()[-15:])})
    ok = not errs and all(r["ok"] for r in runs)
    feedback = ("验证通过：语法无误，测试全过。" if ok else
                "验证未过，请据此修复后重跑：\n" +
                "\n".join([f"语法错误 {e['path']}:{e['line']} {e['message']}" for e in errs] +
                          [ln for r in runs for ln in r["failure_excerpt"]] +
                          [r["tail"] for r in runs if not r["ok"]])[:4000])
    return {"ok": ok, "syntax_errors": errs, "runs": runs,
            "tests_ran": sum(r["tests_ran"] for r in runs),
            "elapsed_sec": round(time.time() - started, 2),
            "feedback_for_model": feedback,
            "note": "失败摘录供回喂模型/人工修复；本工具不自动改代码"}
