"""tkinter GUI：中文界面、分组面板、深/浅色一致配色（右上角切换）。
左文件树，右：搜索与问答 / 智能体团队 / 提案与命令 / 模型端点。
写文件与跑命令都弹确认框；无模型端点时状态栏明说离线模式；
团队模式只生成提案，写入仍走确认框，绝不自动落盘。"""
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog
from .core import Workspace, LLMConfig, save_config, VERSION
from .team import Team, format_run
from .harness import GUIDELINES, EndpointBook, SessionStore, guideline_prompt
from .minimal import analyze_workspace, format_report
from .insight import doctor, format_doctor, format_impact, format_secrets, impact, scan_secrets

THEMES = {
    "light": {"bg": "#f4f8f5", "surface": "#ffffff", "text": "#22332a",
              "muted": "#5a6b60", "accent": "#2e7d5b", "select": "#cfe8da"},
    "dark":  {"bg": "#1c2420", "surface": "#27312c", "text": "#e6f0ea",
              "muted": "#9db3a7", "accent": "#3fa37c", "select": "#33503f"},
}
BG, ACCENT, MUTED = THEMES["light"]["bg"], THEMES["light"]["accent"], THEMES["light"]["muted"]


def build_app(root, ws=None):
    ws = ws or Workspace(".")
    root.title(f"小狗编程 puppy-code v{VERSION}")
    root.geometry("1180x780")
    root.configure(bg=BG)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure("TFrame", background=BG)
    style.configure("TLabel", background=BG, foreground="#22332a")
    style.configure("Accent.TButton", foreground="white", background=ACCENT)

    status = tk.StringVar()
    root_var = tk.StringVar(value=str(ws.root))
    query = tk.StringVar(); question = tk.StringVar(); command = tk.StringVar()
    base_url = tk.StringVar(value=ws.config.base_url)
    model = tk.StringVar(value=ws.config.model)
    state = {"ws": ws, "proposal_id": None, "theme": "light", "team_run_id": None}
    goal = tk.StringVar()

    def set_status(msg):
        cfg = state["ws"].config
        mode = f"模型：{cfg.model}" if cfg.configured else "离线规则模式（未配置模型端点）"
        status.set(f"{msg}　|　{mode}　|　写文件/跑命令都会先请你确认")

    top = ttk.Frame(root); top.pack(fill="x", padx=10, pady=8)
    ttk.Label(top, text="🐶 小狗编程", font=("", 15, "bold")).pack(side="left")
    ttk.Entry(top, textvariable=root_var, width=46).pack(side="left", padx=8)
    body = ttk.Frame(root); body.pack(fill="both", expand=True, padx=10)
    left = ttk.Frame(body); left.pack(side="left", fill="y")
    ttk.Label(left, text="文件树（双击读文件）").pack(anchor="w")
    tree_box = tk.Listbox(left, width=38, bg="white", fg="#22332a",
                          selectbackground="#cfe8da", relief="flat")
    tree_box.pack(fill="y", expand=True)
    right = ttk.Frame(body); right.pack(side="left", fill="both", expand=True, padx=10)
    out = tk.Text(right, wrap="word", bg="white", fg="#22332a", relief="flat", height=24)
    out.pack(fill="both", expand=True)
    ttk.Label(root, textvariable=status).pack(fill="x", padx=10, pady=6)

    def show(text):
        out.delete("1.0", "end"); out.insert("1.0", text)

    def refresh():
        try:
            state["ws"] = Workspace(root_var.get().strip() or ".")
            files = state["ws"].index(refresh=True)
            tree_box.delete(0, "end")
            for f in files:
                tree_box.insert("end", f.path)
            show(state["ws"].explain())
            set_status(f"已索引 {len(files)} 个文件")
        except Exception as e:
            messagebox.showerror("打开失败", str(e))

    def open_dir():
        d = filedialog.askdirectory()
        if d:
            root_var.set(d); refresh()

    def read_selected(_=None):
        if not tree_box.curselection():
            return
        path = tree_box.get(tree_box.curselection()[0])
        try:
            show(state["ws"].read_file(path)); set_status(f"已读 {path}")
        except Exception as e:
            messagebox.showerror("读取失败", str(e))

    def do_search():
        hits = state["ws"].search(query.get())
        syms = state["ws"].search_symbol(query.get())
        show(f"全文命中 {len(hits)} 处：\n" + "\n".join(f"{h.path}:{h.line}  {h.text}" for h in hits)
             + "\n\n符号：\n" + ("\n".join(f"{a}::{b}" for a, b in syms) or "无"))
        set_status("搜索完成")

    def do_ask():
        q = question.get().strip()
        if not q:
            return
        set_status("思考中…（模型请求在后台，不卡界面）")
        def work():
            try:
                text, is_model = state["ws"].ask(q)
                root.after(0, lambda: (show(("[模型回答]\n" if is_model else "") + text),
                                       set_status("回答完成；如有提案在下方确认应用")))
                props = [p for p in state["ws"].proposals() if p.status == "pending"]
                if props:
                    state["proposal_id"] = props[-1].id
            except Exception as e:
                root.after(0, lambda: (messagebox.showerror("问答失败", str(e)), set_status("问答失败")))
        threading.Thread(target=work, daemon=True).start()

    def do_proposals():
        props = state["ws"].proposals()
        show("\n\n".join(f"{p.id} [{p.status}] {p.path} {p.reason}\n{p.diff}" for p in props)
             or "暂无提案。问模型或用 CLI propose-* 生成。")
        pending = [p for p in props if p.status == "pending"]
        state["proposal_id"] = pending[-1].id if pending else None
        set_status(f"共 {len(props)} 个提案" + (f"，待确认：{state['proposal_id']}" if pending else ""))

    def do_apply():
        pid = state["proposal_id"]
        if not pid:
            messagebox.showinfo("小狗编程", "没有待确认的提案，先点「看提案 diff」"); return
        prop = next(p for p in state["ws"].proposals() if p.id == pid)
        if not messagebox.askyesno("确认写文件", f"将把提案 {pid} 写入 {prop.path}。\n\n{prop.diff[:1500]}\n\n确认写入？"):
            set_status("已取消写入，文件未改动"); return
        try:
            state["ws"].apply_proposal(pid, confirmed=True)
            set_status(f"已写入 {prop.path}，可回滚"); refresh()
        except Exception as e:
            messagebox.showerror("写入失败", str(e))

    def do_undo():
        if not messagebox.askyesno("确认回滚", "把上次写入回滚到检查点？"):
            return
        try:
            path = state["ws"].undo_last(confirmed=True)
            set_status(f"已回滚 {path}"); refresh()
        except Exception as e:
            messagebox.showerror("回滚失败", str(e))

    def do_run():
        cmd = command.get().strip()
        if not cmd:
            return
        try:
            state["ws"].check_command(cmd)
        except Exception as e:
            messagebox.showerror("命令被拒绝", str(e)); return
        if not messagebox.askyesno("确认运行命令", f"在工作区运行：\n{cmd}\n\n确认？"):
            set_status("已取消运行"); return
        set_status("命令运行中…")
        def work():
            r = state["ws"].run_command(cmd, confirmed=True)
            root.after(0, lambda: (show(r["stdout"] + ("\n[stderr]\n" + r["stderr"] if r["stderr"] else "")
                                        + f"\n[退出码 {r['code']}]"), set_status("命令完成")))
        threading.Thread(target=work, daemon=True).start()

    def do_config():
        cfg = LLMConfig(base_url.get().strip(), model.get().strip(), state["ws"].config.api_key)
        save_config(cfg); state["ws"].config = cfg
        set_status("端点配置已保存（key 用 CLI config set 设置，不在界面回显）")

    def apply_theme(name=None):
        state["theme"] = name or ("dark" if state["theme"] == "light" else "light")
        t = THEMES[state["theme"]]
        root.configure(bg=t["bg"])
        style.configure("TFrame", background=t["bg"])
        style.configure("TLabelframe", background=t["bg"], foreground=t["text"])
        style.configure("TLabelframe.Label", background=t["bg"], foreground=t["text"])
        style.configure("TLabel", background=t["bg"], foreground=t["text"])
        style.configure("Accent.TButton", foreground="white", background=t["accent"])
        for w in (tree_box, out):
            w.configure(bg=t["surface"], fg=t["text"], selectbackground=t["select"])
        out.configure(insertbackground=t["text"])  # 只有 Text 有光标色
        theme_btn.configure(text="浅色" if state["theme"] == "dark" else "深色")
        set_status("已切换" + ("深色" if state["theme"] == "dark" else "浅色") + "主题")

    theme_btn = ttk.Button(top, text="深色", command=lambda: apply_theme())
    theme_btn.pack(side="right")
    ttk.Button(top, text="打开目录…", command=open_dir).pack(side="left")
    ttk.Button(top, text="重新索引", style="Accent.TButton", command=refresh).pack(side="left", padx=6)
    tree_box.bind("<Double-Button-1>", read_selected)

    def do_team(plan_only=False):
        g = goal.get().strip()
        if not g:
            messagebox.showinfo("小狗编程", "先在团队面板填一个任务目标"); return
        set_status("团队" + ("拆解" if plan_only else "运行") + "中…（规划/执行/审查/测试）")
        def work():
            try:
                team = Team(state["ws"])
                run = team.plan(g) if plan_only else team.run(g)
                state["team_run_id"] = run.id
                pending = [pid for t in run.tasks for pid in t.proposal_ids]
                if pending:
                    state["proposal_id"] = pending[-1]
                root.after(0, lambda: (show(format_run(run)),
                                       set_status("团队完成；有提案时点「确认应用提案」写入")))
            except Exception as e:
                root.after(0, lambda: (messagebox.showerror("团队失败", str(e)),
                                       set_status("团队失败（已诚实报错，未自动落盘）")))
        threading.Thread(target=work, daemon=True).start()

    def do_team_export():
        if not state["team_run_id"]:
            messagebox.showinfo("小狗编程", "还没有团队运行记录，先拆解或运行一次"); return
        path = filedialog.asksaveasfilename(defaultextension=".json",
                                            filetypes=[("JSON", "*.json")])
        if not path:
            return
        try:
            # 导出到用户选定位置：写沙箱外需用户亲选路径，此处按其选择写入
            import json as _json
            from dataclasses import asdict as _asdict
            run = Team(state["ws"]).get_run(state["team_run_id"])
            with open(path, "w", encoding="utf-8") as f:
                f.write(_json.dumps({"version": VERSION, "run": _asdict(run)},
                                    ensure_ascii=False, indent=2))
            set_status(f"团队记录已导出 {path}")
        except Exception as e:
            messagebox.showerror("导出失败", str(e))

    # 分组一：搜索与问答
    g1 = ttk.LabelFrame(right, text="搜索与问答"); g1.pack(fill="x", pady=3)
    for label, var, buttons in [
            ("搜索", query, [("全文+符号搜索", do_search)]),
            ("提问", question, [("问一问", do_ask),
                                ("只读计划", lambda: show(state["ws"].plan(question.get()))),
                                ("项目规则", lambda: show(
                                    "\n\n".join(f"[{r['path']}]\n{r['text']}"
                                                 for r in state["ws"].project_rules())
                                    or "无 AGENTS.md/CLAUDE.md 等规则文件")),
                                ("仓库地图", lambda: show(
                                    state["ws"].repo_map(4000, focus=question.get())))] )]:
        row = ttk.Frame(g1); row.pack(fill="x", pady=3)
        ttk.Label(row, text=label, width=6).pack(side="left")
        ttk.Entry(row, textvariable=var).pack(side="left", fill="x", expand=True)
        for text, fn in buttons:
            ttk.Button(row, text=text, command=fn).pack(side="left", padx=4)
    # 分组二：智能体团队（v1.1 入口）
    g2 = ttk.LabelFrame(right, text="智能体团队：规划 → 并行只读 → 执行提案 → 审查 → 测试建议（不自动落盘）")
    g2.pack(fill="x", pady=3)
    row = ttk.Frame(g2); row.pack(fill="x", pady=3)
    ttk.Label(row, text="目标", width=6).pack(side="left")
    ttk.Entry(row, textvariable=goal).pack(side="left", fill="x", expand=True)
    ttk.Button(row, text="团队拆解", command=lambda: do_team(True)).pack(side="left", padx=4)
    ttk.Button(row, text="团队运行", style="Accent.TButton",
               command=lambda: do_team(False)).pack(side="left", padx=4)
    ttk.Button(row, text="导出记录 JSON", command=do_team_export).pack(side="left", padx=4)
    # 分组三：提案与命令
    g3 = ttk.LabelFrame(right, text="提案与命令（写文件/跑命令都先确认）"); g3.pack(fill="x", pady=3)
    row = ttk.Frame(g3); row.pack(fill="x", pady=3)
    ttk.Label(row, text="命令", width=6).pack(side="left")
    ttk.Entry(row, textvariable=command).pack(side="left", fill="x", expand=True)
    ttk.Button(row, text="运行（白名单）", command=do_run).pack(side="left", padx=4)
    row = ttk.Frame(g3); row.pack(fill="x", pady=3)
    for text, fn in [("看提案 diff", do_proposals), ("确认应用提案", do_apply), ("回滚上次写入", do_undo),
                     ("会话记录", lambda: show("\n".join(
                         f"{r['t']} [{r['kind']}] {r['detail']}" for r in state["ws"].history()) or "暂无"))]:
        ttk.Button(row, text=text, command=fn).pack(side="left", padx=4)
    # 分组四：模型端点
    g4 = ttk.LabelFrame(right, text="模型端点（可选；不配走离线规则模式）"); g4.pack(fill="x", pady=3)
    row = ttk.Frame(g4); row.pack(fill="x", pady=3)
    ttk.Label(row, text="端点", width=6).pack(side="left")
    ttk.Entry(row, textvariable=base_url, width=34).pack(side="left")
    ttk.Label(row, text="模型").pack(side="left", padx=4)
    ttk.Entry(row, textvariable=model, width=20).pack(side="left")
    ttk.Button(row, text="保存配置", command=do_config).pack(side="left", padx=4)
    ttk.Label(g4, text="例：Ollama http://localhost:11434/v1 · LM Studio http://localhost:1234/v1").pack(anchor="w")

    # 分组五：多会话 / 极简审查 / 准则库（v1.3）
    session_title = tk.StringVar()
    def do_session_new():
        title = session_title.get().strip() or "未命名会话"
        try:
            s = SessionStore(state["ws"]).create(
                title, guidelines=["简洁优先", "极简阶梯", "安全确认"])
            state["session_id"] = s.id
            show(f"已新建会话 {s.id}「{s.title}」（默认注入简洁/极简/安全准则）\n"
                 "用 CLI session-add-file 加上下文、session-ask 在会话内提问，"
                 "或点「会话列表」看全部。")
            set_status(f"当前会话 {s.id}")
        except Exception as e:
            messagebox.showerror("新建会话失败", str(e))
    def do_session_list():
        store = SessionStore(state["ws"])
        rows = []
        for s in store.list():
            m = store.context_manifest(s.id)
            rows.append(f"{s.id}「{s.title}」消息{len(s.messages)} "
                        f"上下文{len(s.context_files)}文件 "
                        f"token估算{m['total_tokens_est']}")
        show("\n".join(rows) or "暂无会话，先在上方填标题新建。")
        set_status("会话列表（token 为估算）")
    def do_minimal():
        set_status("极简审查中…")
        def work():
            try:
                text = format_report(analyze_workspace(state["ws"]))
                root.after(0, lambda: (show(text), set_status("极简审查完成（只建议不自动改）")))
            except Exception as e:
                root.after(0, lambda: messagebox.showerror("审查失败", str(e)))
        threading.Thread(target=work, daemon=True).start()
    def do_endpoint_test():
        set_status("测试端点中…")
        def work():
            try:
                r = EndpointBook().test()
                root.after(0, lambda: (show(f"端点可用：{r['base_url']}\n"
                                            f"/models 返回：{', '.join(r['models'][:20]) or '（空）'}"),
                                       set_status("端点测试通过")))
            except Exception as e:
                root.after(0, lambda: (messagebox.showerror("端点不可用", str(e)),
                                       set_status("端点测试失败（已诚实报错）")))
        threading.Thread(target=work, daemon=True).start()
    g5 = ttk.LabelFrame(right, text="多会话 / 极简审查 / 准则库（v1.3）"); g5.pack(fill="x", pady=3)
    row = ttk.Frame(g5); row.pack(fill="x", pady=3)
    ttk.Label(row, text="会话", width=6).pack(side="left")
    ttk.Entry(row, textvariable=session_title).pack(side="left", fill="x", expand=True)
    for text, fn in [("新建会话", do_session_new), ("会话列表", do_session_list),
                     ("极简审查", do_minimal),
                     ("准则库", lambda: show("中文编码准则库（自写）：\n"
                                             + guideline_prompt())),
                     ("测试端点", do_endpoint_test)]:
        ttk.Button(row, text=text, command=fn).pack(side="left", padx=4)

    # 分组六：影响面 / 健康检查 / 密钥扫描（v1.4）
    g6 = ttk.LabelFrame(right, text="改前体检：影响面 / doctor / 密钥扫描（v1.4，只读）")
    g6.pack(fill="x", pady=3)
    row = ttk.Frame(g6); row.pack(fill="x", pady=3)
    ttk.Label(row, text="目标", width=6).pack(side="left")
    ttk.Entry(row, textvariable=query).pack(side="left", fill="x", expand=True)
    for text, fn in [("影响面", lambda: show(format_impact(
                        impact(state["ws"], query.get().strip())))),
                     ("健康检查", lambda: show(format_doctor(doctor(state["ws"])))),
                     ("密钥扫描", lambda: show(format_secrets(
                        scan_secrets(state["ws"]))))]:
        ttk.Button(row, text=text, command=fn).pack(side="left", padx=4)

    refresh()
    return {"root": root, "state": state, "tree_box": tree_box, "out": out, "status": status,
            "refresh": refresh, "search": do_search, "query": query,
            "goal": goal, "team": do_team, "apply_theme": apply_theme}


def run_gui(ws=None):
    root = tk.Tk()
    build_app(root, ws)
    root.mainloop()
    return 0
