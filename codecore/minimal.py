"""极简审查（v1.3 新增）：对代码做复杂度/重复/过度抽象检查，给精简建议报告。

思路借鉴 ponytail 的 YAGNI 阶梯与 karpathy-skills 的「简洁优先/外科手术」
（只学思想、检查规则与文案全自写，见 RESEARCH.md v1.3 追加）。
纯标准库：Python 用 ast 真解析，其余语言用行级启发式。
诚实边界：规则引擎不是语义审查，「疑似未用/薄包装」可能误报
（动态调用、框架入口、对外 API），报告里逐条标注需人工确认，绝不自动删代码。
"""
import ast, hashlib, re
from collections import Counter, defaultdict

# 阈值（写死常量，报告里会明示，避免黑箱）
MAX_FUNC_LINES = 60
MAX_PARAMS = 6
MAX_NESTING = 4
MAX_BRANCHES = 12
MAX_FILE_LINES = 800
MAX_LINE_LEN = 120
DUP_WINDOW = 5          # 连续多少行规范化后完全相同算重复块
MIN_DUP_LINE = 12       # 太短的行（}、pass 等）不参与重复判定

_SUGGESTIONS = {
    "long-function": "拆小函数：先抽出独立步骤，或按「极简阶梯」看有没有整段可删/可复用标准库",
    "many-params": "参数过多：合并成一个数据对象，或删掉没人传的「预留」参数（YAGNI）",
    "deep-nesting": "嵌套过深：用提前返回（guard clause）拍平，少一层 if 少一层心智负担",
    "complex-function": "分支过多：查表/字典分发代替 if 链，或拆成几个小函数各自可测",
    "thin-wrapper": "薄包装嫌疑：只转调一层且无附加逻辑，可考虑直接用被调函数（人工确认）",
    "single-method-class": "过度抽象嫌疑：只有一个方法的类可考虑降为普通函数（人工确认）",
    "unused-import": "未用导入：删掉（自己改动产生的更要清）",
    "bare-except": "裸 except/吞异常：至少记录或缩小捕获范围，别把真错误藏起来",
    "duplicate-block": "重复代码块：抽成一个函数/常量共用，改一处不用改多处",
    "maybe-unused": "疑似未被引用：确认不是入口/API/动态调用后可删（人工确认，勿盲删）",
    "long-file": "文件过长：按职责拆文件，或先删死代码再谈拆分",
    "long-line": "超长行：拆行提升可读性（不影响逻辑）",
    "todo": "遗留 TODO/FIXME：要么排期做掉，要么删掉过期注释",
}


def _finding(path, line, kind, level, msg):
    return {"path": path, "line": line, "kind": kind, "level": level,
            "msg": msg, "suggestion": _SUGGESTIONS.get(kind, "")}


def _nesting_depth(node, depth=0):
    best = depth
    for child in ast.iter_child_nodes(node):
        # elif 是 orelse 里的单个 If，不算多一层嵌套
        is_elif = isinstance(node, ast.If) and node.orelse == [child] \
            and isinstance(child, ast.If)
        d = depth + 1 if isinstance(child, (ast.If, ast.For, ast.While,
                                            ast.With, ast.Try)) \
            and not is_elif else depth
        best = max(best, _nesting_depth(child, d))
    return best


def _analyze_python(path, text, findings):
    try:
        tree = ast.parse(text)
    except SyntaxError as e:
        findings.append(_finding(path, e.lineno or 1, "todo", "high",
                                 f"Python 语法错误，无法解析：{e.msg}"))
        return
    imported = {}   # 名字 -> 行号
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                imported[(a.asname or a.name).split(".")[0]] = node.lineno
        elif isinstance(node, ast.ImportFrom):
            for a in node.names:
                if a.name != "*":
                    imported[a.asname or a.name] = node.lineno
        elif isinstance(node, ast.Name):
            used.add(node.id)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            used.add(node.value)  # __all__ 再导出等字符串引用
        elif isinstance(node, ast.Attribute):
            n = node
            while isinstance(n, ast.Attribute):
                n = n.value
            if isinstance(n, ast.Name):
                used.add(n.id)
    for name, line in imported.items():
        if name not in used:
            findings.append(_finding(path, line, "unused-import", "low",
                                     f"导入 {name} 但从未使用"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            span = (node.end_lineno or node.lineno) - node.lineno + 1
            if span > MAX_FUNC_LINES:
                findings.append(_finding(
                    path, node.lineno, "long-function", "medium",
                    f"函数 {node.name} 有 {span} 行（阈值 {MAX_FUNC_LINES}）"))
            params = len(node.args.args) + len(node.args.kwonlyargs)
            if params > MAX_PARAMS:
                findings.append(_finding(
                    path, node.lineno, "many-params", "medium",
                    f"函数 {node.name} 有 {params} 个参数（阈值 {MAX_PARAMS}）"))
            depth = _nesting_depth(node)
            if depth > MAX_NESTING:
                findings.append(_finding(
                    path, node.lineno, "deep-nesting", "medium",
                    f"函数 {node.name} 嵌套深度 {depth}（阈值 {MAX_NESTING}）"))
            branches = sum(1 for n in ast.walk(node) if isinstance(
                n, (ast.If, ast.For, ast.While, ast.BoolOp, ast.IfExp,
                    ast.ExceptHandler)))
            if branches > MAX_BRANCHES:
                findings.append(_finding(
                    path, node.lineno, "complex-function", "medium",
                    f"函数 {node.name} 分支约 {branches} 处（阈值 {MAX_BRANCHES}）"))
            body = [n for n in node.body if not (
                isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)
                and isinstance(n.value.value, str))]
            if len(body) == 1 and isinstance(body[0], ast.Return) \
                    and isinstance(body[0].value, ast.Call) \
                    and not node.name.startswith(("test_", "__")):
                findings.append(_finding(
                    path, node.lineno, "thin-wrapper", "low",
                    f"函数 {node.name} 只是转调一层（薄包装嫌疑）"))
        elif isinstance(node, ast.ClassDef):
            methods = [n for n in node.body if isinstance(
                n, (ast.FunctionDef, ast.AsyncFunctionDef))
                and n.name != "__init__"]
            if len(methods) == 1 and not node.bases:
                findings.append(_finding(
                    path, node.lineno, "single-method-class", "low",
                    f"类 {node.name} 只有一个方法（过度抽象嫌疑）"))
        elif isinstance(node, ast.ExceptHandler):
            if node.type is None:
                findings.append(_finding(path, node.lineno, "bare-except",
                                         "medium", "裸 except: 捕获一切异常"))
            elif len(node.body) == 1 and isinstance(node.body[0], ast.Pass):
                findings.append(_finding(path, node.lineno, "bare-except",
                                         "medium", "except 后直接 pass，吞掉异常"))


def _analyze_generic(path, text, findings):
    lines = text.splitlines()
    if len(lines) > MAX_FILE_LINES:
        findings.append(_finding(path, 1, "long-file", "medium",
                                 f"文件 {len(lines)} 行（阈值 {MAX_FILE_LINES}）"))
    long_lines = [i for i, l in enumerate(lines, 1) if len(l) > MAX_LINE_LEN]
    if long_lines:
        findings.append(_finding(
            path, long_lines[0], "long-line", "low",
            f"{len(long_lines)} 行超过 {MAX_LINE_LEN} 字符（首处第 {long_lines[0]} 行）"))
    todos = [i for i, l in enumerate(lines, 1)
             if re.search(r"\b(TODO|FIXME|XXX)\b", l)]
    if todos:
        findings.append(_finding(path, todos[0], "todo", "low",
                                 f"{len(todos)} 处 TODO/FIXME（首处第 {todos[0]} 行）"))


def _duplicates(texts, findings):
    """跨文件重复块：规范化行（去空白/注释行/短行）滑动窗口哈希。"""
    windows = defaultdict(list)  # hash -> [(path, 起始行)]
    for path, text in texts.items():
        norm = []
        for i, line in enumerate(text.splitlines(), 1):
            s = re.sub(r"\s+", " ", line.strip())
            if len(s) >= MIN_DUP_LINE and not s.startswith(("#", "//", "*")):
                norm.append((i, s))
        for j in range(len(norm) - DUP_WINDOW + 1):
            chunk = "\n".join(s for _i, s in norm[j:j + DUP_WINDOW])
            h = hashlib.sha1(chunk.encode()).hexdigest()
            windows[h].append((path, norm[j][0]))
    reported = set()
    for places in windows.values():
        if len(places) < 2:
            continue
        key = tuple(sorted(places))
        if key in reported:
            continue
        reported.add(key)
        where = "、".join(f"{p}:{ln}" for p, ln in sorted(places)[:4])
        findings.append(_finding(
            sorted(places)[0][0], sorted(places)[0][1], "duplicate-block",
            "medium", f"{DUP_WINDOW} 行代码重复出现在 {len(places)} 处：{where}"))


def _maybe_unused(ws, texts, findings):
    """定义了但全工作区只出现一次的函数（排除测试/入口/魔术方法）。"""
    all_text = "\n".join(texts.values())
    for f in ws.index():
        if "test" in f.path.lower():
            continue
        for sym in f.symbols:
            if sym.startswith(("test_", "__")) or sym in ("main",):
                continue
            if len(re.findall(r"\b" + re.escape(sym) + r"\b", all_text)) <= 1:
                findings.append(_finding(
                    f.path, 1, "maybe-unused", "low",
                    f"{sym} 定义后全工作区无引用（疑似死代码）"))


def analyze_workspace(ws, paths=None):
    """审查整个工作区（或指定文件清单）。返回 dict：findings/计数/评分。"""
    files = ws.index()
    if paths:
        wanted = {ws.rel(ws.resolve(p)) for p in paths}  # 沙箱校验
        files = [f for f in files if f.path in wanted]
    texts, findings = {}, []
    for f in files:
        try:
            text = ws.resolve(f.path).read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        texts[f.path] = text
        _analyze_generic(f.path, text, findings)
        if f.path.endswith(".py"):
            _analyze_python(f.path, text, findings)
    _duplicates(texts, findings)
    if not paths:  # 指定文件时引用范围不全，不判未用，免误报
        _maybe_unused(ws, texts, findings)
    findings.sort(key=lambda x: ({"high": 0, "medium": 1, "low": 2}[x["level"]],
                                 x["path"], x["line"]))
    by_kind = Counter(x["kind"] for x in findings)
    by_level = Counter(x["level"] for x in findings)
    total_lines = sum(t.count("\n") + 1 for t in texts.values())
    # 评分：每千行扣分密度，避免大仓库天然低分；下限 0
    penalty = by_level["high"] * 5 + by_level["medium"] * 2 + by_level["low"] * 0.5
    density = penalty * 1000 / max(total_lines, 500)  # 小文件不因行数少被密度误杀
    score = max(0, round(100 - density))
    return {"files": len(texts), "lines": total_lines, "findings": findings,
            "by_kind": dict(by_kind), "by_level": dict(by_level),
            "score": score,
            "thresholds": {"函数行数": MAX_FUNC_LINES, "参数数": MAX_PARAMS,
                           "嵌套深度": MAX_NESTING, "分支数": MAX_BRANCHES,
                           "文件行数": MAX_FILE_LINES, "行长": MAX_LINE_LEN,
                           "重复窗口行": DUP_WINDOW}}


def format_report(result, limit=60):
    """把审查结果排成中文精简报告（含每类建议与优先行动清单）。"""
    lines = [f"极简审查报告：{result['files']} 个文件 / {result['lines']} 行，"
             f"精简评分 {result['score']}/100（按每千行问题密度扣分）",
             "阈值：" + "、".join(f"{k}>{v}" for k, v in result["thresholds"].items()),
             f"问题共 {len(result['findings'])} 个："
             + ("、".join(f"{k}×{v}" for k, v in
                          sorted(result["by_kind"].items())) or "无，代码很精简 🎉"),
             ""]
    for x in result["findings"][:limit]:
        lines.append(f"[{x['level']}] {x['path']}:{x['line']} {x['msg']}")
        if x["suggestion"]:
            lines.append(f"    → {x['suggestion']}")
    if len(result["findings"]) > limit:
        lines.append(f"…还有 {len(result['findings']) - limit} 个未列出")
    if result["by_kind"]:
        top = sorted(result["by_kind"].items(), key=lambda kv: -kv[1])[:3]
        lines += ["", "优先精简行动（按出现次数）："]
        lines += [f"{i}. 先处理 {k}（{v} 处）：{_SUGGESTIONS.get(k, '')}"
                  for i, (k, v) in enumerate(top, 1)]
    lines += ["", "诚实说明：规则引擎审查（Python 用 ast，其余行级启发式），"
              "「疑似未用/薄包装/单方法类」可能误报（入口、对外 API、动态调用），"
              "删代码前请人工确认；本报告只建议、绝不自动改/删任何文件。"]
    return "\n".join(lines)
