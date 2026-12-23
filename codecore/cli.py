"""CLI：无参数开 GUI；有子命令走命令行。写文件/跑命令无 --yes 一律拒绝并提示。"""
import argparse, sys
from .core import Workspace, LLMConfig, load_config, save_config, NeedConfirm, SandboxError, VERSION
from .team import Team, format_run, review_proposal


def _ws(args):
    return Workspace(getattr(args, "root", ".") or ".")


def _confirm(args, what):
    if getattr(args, "yes", False):
        return True
    if sys.stdin.isatty():
        return input(f"{what}，确认执行？[y/N] ").strip().lower() in ("y", "yes")
    print(f"⛔ {what}是重要操作，未确认已取消。确认无误后加 --yes 再跑。")
    return False


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        from .gui import run_gui
        return run_gui()
    p = argparse.ArgumentParser(prog="puppy-code", description=f"小狗编程 v{VERSION}（AI 编程智能体，无广告）")
    p.add_argument("--root", default=".", help="代码库目录（默认当前目录）")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("gui", help="打开图形界面")
    sub.add_parser("index", help="索引代码库")
    sub.add_parser("tree", help="文件树")
    sub.add_parser("explain", help="离线解释代码库结构")
    s = sub.add_parser("search", help="全文搜索"); s.add_argument("query"); s.add_argument("--regex", action="store_true")
    s = sub.add_parser("symbol", help="符号搜索"); s.add_argument("name")
    s = sub.add_parser("read", help="读文件"); s.add_argument("path")
    s.add_argument("--start", type=int, default=1); s.add_argument("--end", type=int)
    s = sub.add_parser("plan", help="只读计划草稿"); s.add_argument("task")
    s = sub.add_parser("ask", help="问模型（无端点走离线规则模式）"); s.add_argument("question")
    s.add_argument("--file", action="append", default=[], help="附带文件上下文，可多次")
    s = sub.add_parser("propose-replace", help="生成替换提案（不写入）")
    s.add_argument("path"); s.add_argument("search"); s.add_argument("replace"); s.add_argument("--reason", default="")
    s = sub.add_parser("propose-write", help="生成整文件写入提案（不写入）")
    s.add_argument("path"); s.add_argument("content"); s.add_argument("--reason", default="")
    sub.add_parser("proposals", help="列出提案")
    s = sub.add_parser("diff", help="看提案 diff"); s.add_argument("id")
    s = sub.add_parser("apply", help="确认应用提案（写文件）"); s.add_argument("id"); s.add_argument("--yes", action="store_true")
    s = sub.add_parser("reject", help="拒绝提案"); s.add_argument("id")
    s = sub.add_parser("undo", help="回滚上次写入到检查点"); s.add_argument("--yes", action="store_true")
    s = sub.add_parser("run", help="跑白名单命令（需确认）")
    s.add_argument("--yes", action="store_true"); s.add_argument("--timeout", type=int, default=30)
    s.add_argument("command", nargs=argparse.REMAINDER)
    s = sub.add_parser("config", help="模型端点配置"); s.add_argument("action", choices=["show", "set"])
    s.add_argument("--base-url", default=""); s.add_argument("--model", default=""); s.add_argument("--api-key", default="")
    sub.add_parser("history", help="会话记录")
    s = sub.add_parser("rules", help="看仓库项目规则 AGENTS.md/CLAUDE.md 等")
    s.add_argument("--full", action="store_true", help="打印规则全文")
    s = sub.add_parser("repo-map", help="仓库地图：按符号引用热度排序")
    s.add_argument("--max-chars", type=int, default=4000)
    s.add_argument("--focus", default="", help="关注词，命中的文件加权靠前")
    s = sub.add_parser("apply-batch", help="多文件提案批量确认（整批校验后写入）")
    s.add_argument("ids", nargs="+"); s.add_argument("--yes", action="store_true")
    s = sub.add_parser("team-plan", help="团队模式：规划角色拆解目标（只拆不执行）")
    s.add_argument("goal")
    s = sub.add_parser("team-run", help="团队模式：并行只读→执行提案→审查→测试建议（不自动落盘）")
    s.add_argument("goal")
    s.add_argument("--file", default="", help="离线明确替换：文件路径")
    s.add_argument("--search", default="", help="离线明确替换：原文")
    s.add_argument("--replace", default="", help="离线明确替换：新文")
    s.add_argument("--export", default="", help="运行记录导出 JSON 到工作区内路径")
    sub.add_parser("team-list", help="团队运行记录列表")
    s = sub.add_parser("team-status", help="看某次团队运行状态（自动同步提案确认结果）")
    s.add_argument("id")
    s = sub.add_parser("team-export", help="导出团队运行记录 JSON（无路径打印到终端）")
    s.add_argument("id"); s.add_argument("path", nargs="?", default="")
    s = sub.add_parser("team-review", help="审查角色：检查某提案 diff 风险")
    s.add_argument("id")
    args = p.parse_args(argv)
    try:
        if args.cmd == "gui":
            from .gui import run_gui
            return run_gui(_ws(args))
        if args.cmd == "config":
            if args.action == "show":
                c = load_config()
                print(f"base_url={c.base_url or '（未配置）'}\nmodel={c.model or '（未配置）'}\n"
                      f"api_key={c.masked()}\n状态：{'已配置' if c.configured else '未配置，ask 走离线规则模式'}")
            else:
                old = load_config()
                c = LLMConfig(args.base_url or old.base_url, args.model or old.model,
                              args.api_key or old.api_key)
                print(f"已保存到 {save_config(c)}（key 不回显）")
            return 0
        ws = _ws(args)
        if args.cmd == "index":
            files = ws.index(refresh=True)
            print(f"索引完成：{len(files)} 个文本文件，共 {sum(f.lines for f in files)} 行")
            for f in files[:50]:
                print(f"  {f.path}  [{f.lang}] {f.lines}行 符号:{','.join(f.symbols[:6]) or '-'}")
            if len(files) > 50:
                print(f"  …还有 {len(files)-50} 个")
        elif args.cmd == "tree":
            print(ws.tree())
        elif args.cmd == "explain":
            print(ws.explain())
        elif args.cmd == "search":
            hits = ws.search(args.query, regex=args.regex)
            print(f"命中 {len(hits)} 处" if hits else "无命中")
            for h in hits:
                print(f"{h.path}:{h.line}  {h.text}")
        elif args.cmd == "symbol":
            rows = ws.search_symbol(args.name)
            print("\n".join(f"{a}::{b}" for a, b in rows) or "无此符号")
        elif args.cmd == "read":
            print(ws.read_file(args.path, args.start, args.end))
        elif args.cmd == "plan":
            print(ws.plan(args.task))
        elif args.cmd == "ask":
            text, is_model = ws.ask(args.question, args.file)
            print(("[模型回答]\n" if is_model else "") + text)
        elif args.cmd == "propose-replace":
            prop = ws.propose_replace(args.path, args.search, args.replace, args.reason)
            print(f"提案 {prop.id}（未写入）\n{prop.diff}\n确认应用：apply {prop.id} --yes")
        elif args.cmd == "propose-write":
            prop = ws.propose_write(args.path, args.content, args.reason)
            print(f"提案 {prop.id}（未写入）\n{prop.diff}\n确认应用：apply {prop.id} --yes")
        elif args.cmd == "proposals":
            rows = ws.proposals()
            print("\n".join(f"{x.id} [{x.status}] {x.path} {x.reason}" for x in rows) or "暂无提案")
        elif args.cmd == "diff":
            prop = next((x for x in ws.proposals() if x.id == args.id), None)
            if not prop:
                print(f"提案不存在：{args.id}"); return 1
            print(prop.diff)
        elif args.cmd == "apply":
            if not _confirm(args, f"应用提案 {args.id} 写入文件"):
                return 2
            prop = ws.apply_proposal(args.id, confirmed=True)
            print(f"✅ 已写入 {prop.path}（检查点已存，undo 可回滚）")
        elif args.cmd == "reject":
            ws.reject_proposal(args.id); print(f"已拒绝提案 {args.id}")
        elif args.cmd == "undo":
            if not _confirm(args, "回滚上次写入"):
                return 2
            print(f"✅ 已回滚 {ws.undo_last(confirmed=True)}")
        elif args.cmd == "run":
            cmd = " ".join(args.command).strip()
            if cmd.startswith("-- "):
                cmd = cmd[3:]
            if not cmd:
                print("用法：run --yes -- python -m unittest"); return 1
            ws.check_command(cmd)  # 先校验白名单，再谈确认
            if not _confirm(args, f"运行命令：{cmd}"):
                return 2
            r = ws.run_command(cmd, confirmed=True, timeout=args.timeout)
            print(r["stdout"], end="")
            if r["stderr"]:
                print(r["stderr"], file=sys.stderr)
            print(f"[退出码 {r['code']}]")
            return 0 if r["code"] == 0 else 1
        elif args.cmd == "team-plan":
            print(format_run(Team(ws).plan(args.goal)))
        elif args.cmd == "team-run":
            spec = None
            if args.file or args.search:
                if not (args.file and args.search):
                    print("明确替换需同时给 --file 与 --search（--replace 可为空串删除）")
                    return 1
                spec = (args.file, args.search, args.replace)
            team = Team(ws)
            run = team.run(args.goal, replace_spec=spec)
            print(format_run(run))
            if args.export:
                print(f"运行记录已导出：{team.export_json(run.id, args.export)}")
            return 1 if run.status == "failed" else 0
        elif args.cmd == "team-list":
            rows = Team(ws).list_runs()
            print("\n".join(f"{r.id} [{r.status}] ({r.mode}) {r.goal}" for r in rows)
                  or "暂无团队运行记录")
        elif args.cmd == "team-status":
            print(format_run(Team(ws).get_run(args.id)))
        elif args.cmd == "team-export":
            out = Team(ws).export_json(args.id, args.path or None)
            print(f"已导出：{out}" if args.path else out)
        elif args.cmd == "team-review":
            prop = next((x for x in ws.proposals() if x.id == args.id), None)
            if not prop:
                print(f"提案不存在：{args.id}"); return 1
            risk, findings = review_proposal(prop)
            print(f"审查提案 {prop.id}（{prop.path}）风险={risk}")
            for f in findings:
                print(f"  [{f['level']}] {f['msg']}")
        elif args.cmd == "rules":
            rules = ws.project_rules()
            if not rules:
                print("无项目规则文件（可放 AGENTS.md 写构建/测试命令与约定，"
                      "ask/plan 会自动读）。")
            for r in rules:
                print(f"{r['path']}（{r['chars']} 字"
                      + ("，已截断" if r["truncated"] else "") + "）")
                if args.full:
                    print(r["text"])
        elif args.cmd == "repo-map":
            print(ws.repo_map(args.max_chars, focus=args.focus))
        elif args.cmd == "apply-batch":
            for pid in args.ids:  # 先让用户能核对每份 diff 归属
                prop = next((x for x in ws.proposals() if x.id == pid), None)
                print(f"提案 {pid} → {prop.path if prop else '不存在'}"
                      f" [{prop.status if prop else '?'}]")
            if not _confirm(args, f"批量应用 {len(args.ids)} 个提案写入文件"):
                return 2
            chosen = ws.apply_batch(args.ids, confirmed=True)
            print("✅ 已批量写入：" + ", ".join(x.path for x in chosen)
                  + "（整批检查点已存，undo 整批回滚）")
        elif args.cmd == "history":
            rows = ws.history()
            print("\n".join(f"{r['t']} [{r['kind']}] {r['detail']}" for r in rows) or "暂无会话记录")
        return 0
    except (NeedConfirm, SandboxError, ValueError, KeyError, FileNotFoundError, ConnectionError) as e:
        print(f"⛔ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
