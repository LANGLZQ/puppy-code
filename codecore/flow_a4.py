"""助手四本轮（2026-12-23，不升版）：交接报告 / 上下文打包 / SPEC 脚手架 / 回滚预览。

只学机制自写（见 RESEARCH.md 本轮章节）：wrap-up 交接清单、预算内上下文
打包、SPEC 先行、rewind 前先预览。全部只读；唯一写路径是 spec --propose
生成提案（仍须看 diff 确认才落盘）。不跑任意命令：git 只读子命令白名单
（status/diff --stat/branch --show-current），无 shell、带超时，Windows 兼容
（subprocess 列表参数、路径一律 / 分隔展示）。敏感文件不进上下文包
（复用 core.is_sensitive_path，索引本身已排除）。
"""
import difflib
import json
import re
import shutil
import subprocess
from pathlib import Path

from .core import is_sensitive_path

_GIT_READONLY = (("status", "--porcelain"), ("diff", "--stat"),
                 ("branch", "--show-current"))


def _git(ws, args):
    """只读 git；无 git/非仓库/超时都诚实返回 None，不抛错不假装。"""
    if tuple(args) not in _GIT_READONLY or not shutil.which("git"):
        return None
    try:
        r = subprocess.run(["git", *args], cwd=ws.root, capture_output=True,
                           text=True, timeout=10, shell=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout.strip() if r.returncode == 0 else None


def estimate_tokens(text):
    """粗估：中文约 1 字 1 token、英文约 4 字符 1 token（估算非分词，明说）。"""
    cjk = len(re.findall(r"[一-鿿]", text))
    return cjk + max(0, (len(text) - cjk) // 4)


# ---------- 1. 交接报告 handoff（wrap-up / 会话恢复） ----------
def handoff(ws):
    branch = _git(ws, ["branch", "--show-current"])
    status = _git(ws, ["status", "--porcelain"])
    diffstat = _git(ws, ["diff", "--stat"])
    props = ws.proposals()
    pending = [p for p in props if p.status == "pending"]
    applied = [p for p in props if p.status == "applied"]
    files = ws.index()
    tests = [f.path for f in files
             if Path(f.path).name.startswith("test_") or "/tests/" in f.path]
    lines = ["# 交接报告（只读生成，未改任何文件）",
             f"工作区：{ws.root}  索引文件 {len(files)} 个，测试文件 {len(tests)} 个"]
    if branch is None and status is None:
        lines.append("git：无 git 或不是 git 仓库（未提交改动无法核对，请人工确认）")
    else:
        lines.append(f"git 分支：{branch or '（detached/无提交）'}")
        dirty = [x for x in (status or "").splitlines() if x.strip()]
        lines.append(f"未提交改动 {len(dirty)} 项" + (":" if dirty else "（干净）"))
        lines += [f"  {x}" for x in dirty[:30]]
        if len(dirty) > 30:
            lines.append(f"  …还有 {len(dirty) - 30} 项")
        if diffstat:
            lines.append("diff 统计：\n" + "\n".join("  " + x for x in diffstat.splitlines()[-5:]))
    lines.append(f"提案：待确认 {len(pending)} / 已应用 {len(applied)} / 共 {len(props)}")
    lines += [f"  待确认 {p.id} → {p.path} {p.reason}" for p in pending[:20]]
    hist = ws.history(limit=8)
    if hist:
        lines.append("最近活动：")
        lines += [f"  {r.get('t', '')} [{r.get('kind', '')}] {r.get('detail', '')}" for r in hist]
    lines.append("下一步清单：① 看待确认提案 diff 再决定 apply/reject "
                 "② 跑相关测试（verify --changed …，确认后才真跑）"
                 "③ 未提交改动人工核对后再提交（本工具不自动 commit/push）")
    return "\n".join(lines)


# ---------- 2. 上下文打包 context-pack（预算内、相关性排序） ----------
def context_pack(ws, query, budget=6000):
    """按查询词命中给文件打分，在字数预算内拼规则+地图+命中片段。

    确定性排序（分数降序、路径升序），敏感/被忽略文件不进包（索引已排除，
    这里再挡一层）；超预算截断并明说省略了什么。只打印不写文件。
    """
    budget = max(500, min(int(budget), 60000))
    words = [w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}|[一-鿿]{2,}", query or "")]
    scores, snippets = {}, {}
    for w in words[:6]:
        for h in ws.search(w, limit=60):
            if is_sensitive_path(h.path):
                continue
            scores[h.path] = scores.get(h.path, 0) + 2
            snippets.setdefault(h.path, [])
            if len(snippets[h.path]) < 4:
                snippets[h.path].append(f"{h.path}:{h.line} {h.text}")
    for f in ws.index():
        if is_sensitive_path(f.path):
            continue
        for w in words:
            if any(w.lower() in s.lower() for s in f.symbols):
                scores[f.path] = scores.get(f.path, 0) + 3
    ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))
    parts = [f"# 上下文包：{query}（预算 {budget} 字，相关性为命中计数近似，非语义检索）"]
    rules = ws.rules_text(1500)
    if rules:
        parts.append("## 项目规则（截断）\n" + rules)
    parts.append("## 仓库地图（截断）\n" + ws.repo_map(1200, focus=query))
    included, omitted = [], []
    for path, score in ranked:
        block = f"## {path}（相关分 {score}）\n" + "\n".join(snippets.get(path, []))
        if sum(len(p) + 2 for p in parts) + len(block) > budget:
            omitted.append(path)
            continue
        parts.append(block)
        included.append(path)
    if not ranked:
        parts.append("（无命中文件：换个关键词，或先 index 确认索引范围）")
    text = "\n\n".join(parts)
    text += (f"\n\n--- 打包清单：含 {len(included)} 文件"
             + (f"，预算外省略 {len(omitted)} 个（{', '.join(omitted[:10])}）" if omitted else "")
             + f"；共 {len(text)} 字，token 估算 {estimate_tokens(text)}（估算非精确分词）")
    return text


# ---------- 3. SPEC 脚手架（先计划文档、验收可勾选） ----------
def spec_scaffold(ws, goal):
    words = [w for w in re.findall(r"[A-Za-z_][A-Za-z0-9_]{2,}", goal or "")]
    touched = []
    for w in words[:4]:
        for h in ws.search(w, limit=20):
            if h.path not in touched and not is_sensitive_path(h.path):
                touched.append(h.path)
    tests = [f.path for f in ws.index()
             if Path(f.path).name.startswith("test_") or "/tests/" in f.path]
    rules = [r["path"] for r in ws.project_rules()]
    lines = [f"# SPEC：{goal}", "",
             "> 离线规则脚手架（非模型生成）：把目标拆成可验收清单，动手前先补全/删改。",
             "", "## 目标", f"- {goal}", "",
             "## 可能涉及文件（关键词命中近似，需人工确认）"]
    lines += [f"- {p}" for p in touched[:15]] or ["- （无命中：先 search/symbol 摸底再补）"]
    lines += ["", "## 约束",
              "- 改动走提案→diff→确认，不直接落盘；危险命令确认拦截不放松",
              "- 无广告/无捆绑；只学机制自写，守许可证署名",
              f"- 项目规则：{', '.join(rules) if rules else '无（建议放 AGENTS.md）'}",
              "", "## 验收清单（逐项勾选，全过才算完成）",
              "- [ ] 目标功能真跑通（CLI/GUI 自我使用验证，非只看代码）",
              "- [ ] 新增/更新测试覆盖新功能且全量测试通过",
              f"- [ ] 相关测试已跑：{', '.join(tests[:5]) or '（无测试文件，先补）'}",
              "- [ ] 失败/边界路径有诚实报错（不假装成功）",
              "- [ ] 文档（README/CHANGELOG）与实现一致，短板明说",
              "", "## 验证命令建议（只建议不自动跑，确认后执行）",
              "- python -m unittest discover -s tests",
              "- puppy-code verify --changed <改动文件>（加 --yes 才真跑）",
              "", "## 风险与回滚",
              "- 写入前检查点已存；rewind 先预览、undo --yes 才回滚",
              "- 影响面先看：impact <符号或文件>"]
    return "\n".join(lines)


# ---------- 4. 回滚预览 rewind（只看不写） ----------
def rewind_preview(ws):
    """列检查点并预览 undo 会把什么改回去；绝不写文件。"""
    ck = ws.state / "checkpoints"
    last_file = ck / "last.json"
    if not last_file.is_file():
        return "暂无检查点：还没有经提案确认写入过，无可回滚内容。"
    try:
        data = json.loads(last_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return f"检查点记录损坏（{e}），已停止预览，未改任何文件；请人工核查 .puppy-code/checkpoints。"
    entries = data.get("batch") or [{"id": data.get("id", ""), "path": data.get("path", "")}]
    lines = [f"回滚预览（只读，未写文件）：undo --yes 将恢复 {len(entries)} 个文件到写入前状态"]
    for e in entries:
        bak_file = ck / f"{e['id']}.bak"
        if not bak_file.is_file():
            lines.append(f"  ⚠️ {e['path']}：备份 {e['id']}.bak 缺失，undo 会失败，请勿盲跑")
            continue
        bak = bak_file.read_text(encoding="utf-8", errors="ignore")
        try:
            cur_path = ws.resolve(e["path"])
        except Exception:
            lines.append(f"  ⚠️ {e['path']}：路径越界，已拒绝预览")
            continue
        cur = cur_path.read_text(encoding="utf-8", errors="ignore") if cur_path.is_file() else ""
        if bak == "" and cur:
            lines.append(f"  {e['path']}：原本不存在，回滚将删除该文件（当前 {len(cur.splitlines())} 行）")
        elif bak == cur:
            lines.append(f"  {e['path']}：与备份一致，回滚无实际变化")
        else:
            diff = list(difflib.unified_diff(cur.splitlines(), bak.splitlines(),
                                             "当前", "回滚后", lineterm="", n=1))
            lines.append(f"  {e['path']}：回滚 diff {len(diff)} 行（前 12 行）")
            lines += ["    " + x for x in diff[:12]]
    lines.append("确认无误后执行：undo --yes（本预览不执行任何写入）")
    return "\n".join(lines)
