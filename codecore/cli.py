"""CLI：无参数开 GUI；有子命令走命令行。写文件/跑命令无 --yes 一律拒绝并提示。"""
import argparse, sys
from .core import Workspace, LLMConfig, load_config, save_config, NeedConfirm, SandboxError, VERSION
from .team import Team, format_run, review_proposal
from .harness import GUIDELINES, EndpointBook, SessionStore, ToolHarness, guideline_prompt
from .minimal import analyze_workspace, format_report
from .insight import doctor, format_doctor, format_impact, format_secrets, impact, scan_secrets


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
    # v1.3：多会话 / 工具 harness / 极简审查 / 准则库 / 端点档案
    s = sub.add_parser("session-new", help="新建编码会话（多会话并存）")
    s.add_argument("title"); s.add_argument("--file", action="append", default=[])
    s.add_argument("--guidelines", default="", help="逗号分隔准则名，见 guidelines 命令")
    s.add_argument("--endpoint", default="", help="端点档案名（会话内切模型）")
    sub.add_parser("session-list", help="列出全部会话")
    s = sub.add_parser("session-show", help="看会话上下文清单与 token 估算"); s.add_argument("id")
    s = sub.add_parser("session-add-file", help="给会话加上下文文件")
    s.add_argument("id"); s.add_argument("path")
    s = sub.add_parser("session-ask", help="在会话内提问（记录消息；无端点离线明说）")
    s.add_argument("id"); s.add_argument("question")
    s = sub.add_parser("session-export", help="导出会话 JSON（不含密钥）")
    s.add_argument("id"); s.add_argument("path", nargs="?", default="")
    s = sub.add_parser("session-import", help="从导出 JSON 恢复会话"); s.add_argument("path")
    s = sub.add_parser("session-delete", help="删除会话（需确认）")
    s.add_argument("id"); s.add_argument("--yes", action="store_true")
    sub.add_parser("tools", help="列出 harness 工具注册表（风险分级）")
    s = sub.add_parser("tool", help="经 harness 调工具（命令类须 --yes 且过白名单）")
    s.add_argument("name"); s.add_argument("--args", default="{}", help="JSON 参数")
    s.add_argument("--yes", action="store_true"); s.add_argument("--session", default="")
    sub.add_parser("tool-log", help="工具执行日志（含量拒绝记录）")
    s = sub.add_parser("minimal", help="极简审查：复杂度/重复/过度抽象精简报告")
    s.add_argument("--path", action="append", default=[], help="只审指定文件，可多次")
    s = sub.add_parser("guidelines", help="中文编码准则库（可注入提示词）")
    s.add_argument("--names", default="", help="逗号分隔，只打印选中的")
    s = sub.add_parser("endpoint", help="多模型端点档案 list/add/use/test/remove")
    s.add_argument("action", choices=["list", "add", "use", "test", "remove"])
    s.add_argument("name", nargs="?", default="")
    s.add_argument("--base-url", default=""); s.add_argument("--model", default="")
    s.add_argument("--api-key", default=""); s.add_argument("--yes", action="store_true")
    sub.add_parser("terminal", help="终端助手模式：只读默认/斜杠命令/确认才执行（v1.3）")
    sub.add_parser("context", help="项目上下文：git状态/文件树/语言统计（v1.3）")
    s = sub.add_parser("suggest", help="自然语言→命令建议（--yes 确认后才执行）")
    s.add_argument("text"); s.add_argument("--yes", action="store_true")
    s = sub.add_parser("impact", help="影响面：改符号/文件前看直接+间接引用与相关测试")
    s.add_argument("target", help="符号名或文件路径")
    sub.add_parser("doctor", help="健康检查：索引/忽略/规则/端点/提案/密钥（只读）")
    sub.add_parser("secrets", help="密钥扫描：疑似硬编码密钥位置（只报掩码）")
    sub.add_parser("doctor-e5", help="环境/仓库自检：语法/规则/测试/疑似密钥位置（E5，只读）")
    s = sub.add_parser("verify", help="验证反馈环：受影响测试定位+确认后真跑+失败摘录（E5）")
    s.add_argument("--changed", default="", help="逗号分隔改动文件，空=全部测试")
    s.add_argument("--yes", action="store_true"); s.add_argument("--timeout", type=int, default=120)
    # 助手四本轮（2026-12-23，不升版）：交接/上下文包/SPEC/回滚预览（只读）
    sub.add_parser("handoff", help="交接报告：git/待确认提案/最近活动/下一步（只读）")
    s = sub.add_parser("context-pack", help="上下文打包：预算内按相关性拼规则+地图+命中片段（只读）")
    s.add_argument("query"); s.add_argument("--budget", type=int, default=6000)
    s = sub.add_parser("spec", help="SPEC 脚手架：目标→验收清单（--propose 只生成提案不落盘）")
    s.add_argument("goal"); s.add_argument("--propose", action="store_true")
    s.add_argument("--path", default="SPEC-puppy.md")
    sub.add_parser("rewind", help="回滚预览：看 undo 会恢复什么（只读不写）")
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
        elif args.cmd == "terminal":
            from .terminal import run_repl
            return run_repl(str(ws.root))
        elif args.cmd == "context":
            from .terminal import collect_context, format_context
            print(format_context(collect_context(ws)))
        elif args.cmd == "suggest":
            from .terminal import TerminalAssistant
            a = TerminalAssistant(str(ws.root))
            print(a.handle("/run " + args.text, confirm=args.yes))
        elif args.cmd == "session-new":
            names = [x.strip() for x in args.guidelines.split(",") if x.strip()]
            s = SessionStore(ws).create(args.title, args.file, names, args.endpoint)
            print(f"会话 {s.id} 「{s.title}」上下文 {len(s.context_files)} 文件"
                  f" 准则 {','.join(s.guidelines) or '无'}")
        elif args.cmd == "session-list":
            rows = SessionStore(ws).list()
            print("\n".join(f"{s.id} 「{s.title}」消息{len(s.messages)} "
                            f"上下文{len(s.context_files)}文件"
                            + (f" 端点:{s.endpoint}" if s.endpoint else "")
                            for s in rows) or "暂无会话（session-new 新建）")
        elif args.cmd == "session-show":
            m = SessionStore(ws).context_manifest(args.id)
            print(f"会话 {m['session']}「{m['title']}」消息 {m['messages']} 条"
                  f"（token 估算 {m['messages_tokens_est']}）"
                  f" 准则 {','.join(m['guidelines']) or '无'}"
                  f"（{m['guidelines_tokens_est']}）")
            for f in m["files"]:
                print(f"  {f['path']} {'%d字 token估算%d' % (f['chars'], f['tokens_est']) if f['exists'] else '（已不存在）'}")
            print(f"总 token 估算 {m['total_tokens_est']}。{m['note']}")
        elif args.cmd == "session-add-file":
            s = SessionStore(ws).add_context(args.id, args.path)
            print(f"已加入上下文：{args.path}（共 {len(s.context_files)} 文件）")
        elif args.cmd == "session-ask":
            text, is_model = SessionStore(ws).ask(args.id, args.question, EndpointBook())
            print(("[模型回答]\n" if is_model else "") + text)
        elif args.cmd == "session-export":
            out = SessionStore(ws).export(args.id, args.path or None)
            print(f"已导出：{out}" if args.path else out)
        elif args.cmd == "session-import":
            s, dropped = SessionStore(ws).import_session(args.path)
            print(f"已恢复会话 {s.id}「{s.title}」"
                  + (f"；越界上下文已丢弃：{', '.join(dropped)}" if dropped else ""))
        elif args.cmd == "session-delete":
            if not _confirm(args, f"删除会话 {args.id}"):
                return 2
            SessionStore(ws).delete(args.id, confirmed=True)
            print(f"已删除会话 {args.id}")
        elif args.cmd == "tools":
            for t in ToolHarness(ws).list_tools():
                print(f"{t['name']} [{t['risk']}] {t['desc']}")
        elif args.cmd == "tool":
            import json as _json
            try:
                tool_args = _json.loads(args.args)
            except ValueError as e:
                print(f"--args 不是合法 JSON：{e}"); return 1
            out = ToolHarness(ws, args.session).execute(
                args.name, tool_args, confirmed=args.yes)
            print(_json.dumps(out, ensure_ascii=False, indent=2, default=str))
        elif args.cmd == "tool-log":
            rows = ToolHarness(ws).tool_log()
            print("\n".join(f"{r['t']} {r['tool']} [{r['status']}] {r['ms']}ms"
                            for r in rows) or "暂无工具执行记录")
        elif args.cmd == "minimal":
            print(format_report(analyze_workspace(ws, args.path or None)))
        elif args.cmd == "guidelines":
            names = [x.strip() for x in args.names.split(",") if x.strip()] or None
            print("中文编码准则库（自写，可用 session-new --guidelines 注入提示词）：")
            print(guideline_prompt(names))
            if not names:
                print("可选：" + "、".join(GUIDELINES))
        elif args.cmd == "endpoint":
            book = EndpointBook()
            if args.action == "list":
                rows = book.list()
                print("\n".join(f"{'* ' if r['active'] else '  '}{r['name']} "
                                f"{r['base_url']} 模型:{r['model']} key:{r['api_key']}"
                                for r in rows) or "暂无端点档案（endpoint add 名字 --base-url ... --model ...）")
            elif args.action == "add":
                if not args.name:
                    print("用法：endpoint add 名字 --base-url URL --model 模型 [--api-key KEY]")
                    return 1
                book.add(args.name, args.base_url, args.model, args.api_key)
                print(f"已保存端点档案 {args.name}（key 不回显；endpoint use {args.name} 启用）")
            elif args.action == "use":
                cfg = book.use(args.name)
                ws.config = cfg
                print(f"已切换到 {args.name}：{cfg.base_url} 模型 {cfg.model}")
            elif args.action == "test":
                r = book.test(args.name or None)
                print(f"端点可用：{r['base_url']}，/models 返回 {len(r['models'])} 个模型"
                      + (f"（{', '.join(r['models'][:10])}）" if r["models"] else "")
                      + ("" if r["model_available"] is None else
                         f"；当前模型 {r['model']} {'在列表中' if r['model_available'] else '不在列表中，请核对'}"))
            elif args.action == "remove":
                if not _confirm(args, f"删除端点档案 {args.name}"):
                    return 2
                book.remove(args.name, confirmed=True)
                print(f"已删除端点档案 {args.name}")
        elif args.cmd == "doctor-e5":
            from .verify_e5 import doctor as _doctor
            r = _doctor(ws.root)
            for c in r["checks"]:
                print(f"{'✅' if c['ok'] else '⚠️'} {c['name']}: {c['detail']}")
            for e in r["syntax_errors"]:
                print(f"  语法错误 {e['path']}:{e['line']} {e['message']}")
            for loc in r["secret_locations"]:
                print(f"  疑似密钥 {loc['path']}:{loc['line']}（内容不回显，请核查）")
            print(f"文件 {r['file_count']}，Python {r['py_count']}，测试 {r['test_count']}，健康:{r['healthy']}")
        elif args.cmd == "verify":
            from .verify_e5 import run_verification, verification_plan
            changed = [x.strip() for x in args.changed.split(",") if x.strip()]
            plan = verification_plan(ws.root, changed)
            print("受影响测试（启发式近似）:", "、".join(plan["impact"]["tests"]) or "无")
            print("理由:", plan["impact"]["reason"])
            if not args.yes:
                print("未加 --yes，只看计划不真跑；确认后加 --yes 执行:", " ".join(plan["commands"][0]) if plan["commands"] else "")
            else:
                r = run_verification(ws.root, changed, confirmed=True, timeout=args.timeout)
                print(f"{'✅ 验证通过' if r['ok'] else '❌ 验证未过'}：跑了 {r['tests_ran']} 个测试，{r['elapsed_sec']}s")
                print(r["feedback_for_model"])
                if not r["ok"]:
                    return 1
        elif args.cmd == "impact":
            print(format_impact(impact(ws, args.target)))
        elif args.cmd == "doctor":
            health = doctor(ws); print(format_doctor(health))
            return 1 if health["summary"]["fail"] else 0
        elif args.cmd == "secrets":
            findings = scan_secrets(ws); print(format_secrets(findings))
            return 1 if any(f["level"] == "高风险" for f in findings) else 0
        elif args.cmd == "handoff":
            from .flow_a4 import handoff
            print(handoff(ws))
        elif args.cmd == "context-pack":
            from .flow_a4 import context_pack
            print(context_pack(ws, args.query, args.budget))
        elif args.cmd == "spec":
            from .flow_a4 import spec_scaffold
            text = spec_scaffold(ws, args.goal)
            print(text)
            if args.propose:
                prop = ws.propose_write(args.path, text + "\n", "SPEC 脚手架")
                print(f"\n提案 {prop.id}（未写入）→ {prop.path}；看 diff 后 apply {prop.id} --yes")
        elif args.cmd == "rewind":
            from .flow_a4 import rewind_preview
            print(rewind_preview(ws))
        elif args.cmd == "history":
            rows = ws.history()
            print("\n".join(f"{r['t']} [{r['kind']}] {r['detail']}" for r in rows) or "暂无会话记录")
        return 0
    except (NeedConfirm, SandboxError, ValueError, KeyError, FileNotFoundError, ConnectionError) as e:
        print(f"⛔ {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
