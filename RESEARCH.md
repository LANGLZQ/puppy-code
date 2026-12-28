# 调研：小狗编程 v1.0.0

2026-12-22 用 browser.search 查了 8 家（网络+GitHub 页面）。只学思路，
不抄任何专有/开源代码；本项目代码全部自写，纯标准库。

## 逐家：抽什么优点 → 落地了什么
| 同类 | 抽的优点 | 本项目落地 |
|---|---|---|
| Orca（开源 ADE，Git 工作树并行多智能体、diff 行级批注、BYO 订阅） | 改动先审 diff 再落盘；不绑模型订阅；隔离区里改不污染主检出 | 提案 diff 审完确认才写 + 检查点隔离回滚；自带任意端点。并行工作树 v1 未做（见下） |
| Claude Code（终端智能体、权限模式、沙箱、计划模式、检查点回退） | 重要操作分级确认；只读计划模式；编辑前快照可回退 | 写/跑必须确认；plan 只读命令；写入前检查点 + undo。OS 级沙箱未做，用路径沙箱+白名单替代并明说 |
| OpenCode（开源 MIT、多提供商、Build/Plan 双智能体、undo/redo） | 不绑一家模型；计划与执行分离；可撤销 | OpenAI 兼容端点任意换（含本地）；plan/ask 分离；undo 回滚 |
| Cursor（代码库语义索引、@文件上下文、内联 diff 逐个接受/拒绝） | 先索引整个仓库再回答；改动逐个审 | 索引+全文/符号搜索+ask --file 附上下文；提案逐个确认/拒绝。语义向量索引未做 |
| Aider（开源 Apache-2.0、repo map、SEARCH/REPLACE 编辑块、每改一提交、/undo） | 仓库地图省上下文；SEARCH/REPLACE 是模型易输出的编辑格式 | explain 结构地图（语言/符号/入口）；模型回复解析 FILE/SEARCH/REPLACE 为提案。自动 git 提交未做（怕污染用户仓库，改检查点） |
| Cline（开源 Apache-2.0、Plan/Act、每步审批、影子 git 检查点、.clinerules） | 计划/执行硬隔离；检查点不污染项目历史 | plan 只读；检查点存 .puppy-code 不动用户 git。项目规则文件 v1.1 再做 |
| VS Code Copilot Agent（@workspace 本地索引、改动 Accept/Reject、终端命令需批准） | 本地索引快；终端批准制 | 本地索引；命令白名单+批准+超时 |
| Continue / Roo Code（开源、本地模型 Ollama/LM Studio、BYOK、零遥测） | 本地模型完全离线、代码不出机器；无遥测 | 本地端点优先示例；无端点离线规则模式；零遥测无账号 |

## 没做什么及理由（诚实短板）
- 多轮自主工具调用循环：v1 是「一问一答+提案解析」，模型不能自己连续搜/读/改/测。
  理由：先把确认制与沙箱做扎实，循环放 v1.1，避免无约束自动改代码。
- 语义/向量索引、Tab 补全、LSP：需要 embedding 模型与编辑器集成，纯标准库做不好，宁缺毋滥。
- 并行多智能体/Git 工作树（Orca 式）：复杂度高，v1 单工作区；路线 v1.3。
- OS 级沙箱（Seatbelt/bubblewrap）：跨平台不可移植；用路径沙箱+命令白名单+无 shell 替代，
  并在 README 明说边界——白名单外的程序根本跑不了，但白名单内 python 脚本本身仍可做任意事，
  所以跑命令仍需你确认，这点不假装。
- MCP/插件/技能市场：v1 不做，先核心闭环。
- 自动 git commit（Aider 式）：怕污染用户仓库历史，改本地检查点。
- 云端账号/会员/遥测：故意不做（系列原则：无广告无会员）。

## v1.1.0 追加调研：智能体团队 / 多角色（2026-12-22，网络+GitHub，共 7 家）
只学思路、代码全自写（纯标准库），不抄任何开源/专有代码，守许可证。

| 同类 | 搜到什么 | 抽的优点 → 本项目落地 | 没做什么 |
|---|---|---|---|
| hermes-agent（消息驱动多智能体框架；注：公开资料多为中文博客解析，未找到权威官方仓库，结论按「角色+任务图+消息交接」通用范式取用并在此明说） | 角色=岗位说明书（指令/约束/专属工具子集）；复杂目标拆成有依赖的任务图；无依赖子任务并行协调 | ROLES 岗位表（规划/执行/审查/测试，各带只读约束与职责）；子任务带依赖/负责角色/只读-写标记；只读层线程池真并行后汇总上下文 | 消息总线/Redis、动态选角、跨进程团队——单机纯标准库不需要，未做 |
| AutoGPT（Significant-Gravitas/AutoGPT，目标拆解自主循环→现演进为 AI Experts 团队+人工审后发出） | 给目标自动拆子任务；专员分工+协调者路由；发出前人工审查 | 目标→规划拆解→分角色推进；提案停在「待确认」人工闸门 | 无界自主循环（易死循环烧 token）故意不学；云端 Experts 平台/订阅不做 |
| CrewAI（MIT，role/goal/backstory + Task + sequential/hierarchical Process，async 并行专家，context 传递） | 任务是离散可交付单元；上游输出作下游 context；并行专家后汇总 | 子任务=离散单元（kind/detail/结果）；只读结果汇总进 context 给执行角色；同层并行 | hierarchical 经理模型动态派活、Flows 状态机、记忆系统未做（离线也要能跑） |
| AutoGen（微软，ConversableAgent/GroupChat+Manager 选发言者，UserProxy 人工介入与代码执行，Magentic-One Orchestrator 规划跟踪） | 人工介入是一等公民；协调者跟踪进度；审查/批评回路 | 状态流转（待办/进行/待确认/完成/失败）+运行记录；审查角色独立于执行；写操作人工确认 | 群聊式自由对话（不可预测）不学；自动执行代码不学（仍白名单+确认） |
| OpenHands（MIT，软件智能体，沙箱、确认策略 AlwaysConfirm/ConfirmRisky、安全分析器给动作评风险等级） | 动作风险分级，UNKNOWN 不当安全；规划与执行分离 | 审查角色规则化风险提示（改动行数/敏感路径/密钥样式/危险代码→low/medium/high）；团队全程提案制 | Docker 沙箱、LLM 安全分析器未做（规则版明说边界）；always-approve 模式故意不提供 |
| MetaGPT（MIT，软件公司 SOP：产品/架构/项目/工程/QA，结构化文档交接、任务 DAG） | 固定 SOP 流水线比自由聊天可靠；角色交接用结构化产物 | 固定流水线：规划拆解→并行只读→执行提案→审查→测试建议；运行记录 JSON 结构化导出 | 五角色全流水线生成整项目未做（本工具是改现有代码库）；PRD/架构文档生成未做 |
| LangGraph（状态图+checkpointer 持久化+interrupt 人工闸门+supervisor/worker 扇出） | 状态显式建模、可持久化可恢复；人工闸门暂停等批准 | 运行/子任务状态显式落盘（.puppy-code/team-runs.json），提案确认后 team-status 同步状态；扇出并行只读 | 图运行时/时间旅行回放未做；断点续跑未做（记录可查、需重跑） |

### v1.1 没做什么（诚实短板）
- 离线模式执行角色不能凭空写代码（非 AI 不假装）：只能按用户给的明确替换生成提案，
  或配本地/云端模型端点后由模型生成；拆解也是关键词规则，不如模型拆解细。
- 团队是单进程线程并行（只读），不是多进程/多机/工作树隔离的真多智能体；
  写类子任务只有一个提案任务串行（防冲突，故意的）。
- 审查是规则引擎不是语义审查：查规模/敏感路径/密钥样式/危险模式，
  查不出逻辑错误；测试角色只给命令建议不自动跑（确认制优先）。
- 无断点续跑/重试策略：子任务失败即整轮标失败并记录，需修正后重跑。

## v1.2.0 追加调研：项目规则 / 仓库地图 / 批量确认（2026-12-22 晚上轮）
来源：网络横评（Drydock/EdenAI/TechSy/Codurvy 2026 编程智能体榜单，覆盖
Claude Code/Codex/Cursor/Copilot/OpenCode/Cline/Aider/Windsurf/Devin/
OpenHands/Kilo/goose）+ 上下文文件专题（AGENTS.md 开放标准、output.ai
上下文分层、codeharness 格式对比）+ GitHub（agentctx、claude-init 的
多工具规则文件生成）。只学机制、代码自写。
| 同类 | 抽的优点 → 落地 | 没做什么 |
|---|---|---|
| AGENTS.md 标准（Codex/Cursor/Copilot/OpenCode 原生读） | 仓库自带规则=构建/测试命令+约定+禁区，agent 每轮自动读 → project_rules 读 AGENTS/CLAUDE/CONVENTIONS/Copilot/Cursor rules，plan 列出、ask 注入 | 不自动生成/改写用户规则文件（只读，避免擅自落盘） |
| Aider repo map（tree-sitter+PageRank+token 预算） | 预算内结构图省上下文 → repo_map 符号+跨文件引用计数排序、focus 加权、字数预算 | 非 tree-sitter/PageRank，诚实标注近似；无语义索引 |
| Cursor 多文件编辑逐个 Accept/Reject、Claude Code 检查点 | 多文件改动整批审、整批回滚 → apply-batch 整批校验/检查点/undo，任一过期整批拒绝 | 无行级部分接受、无工作树隔离（路线 v1.3+） |
| Cline/OpenCode Plan/Act、BYOK 本地模型 | 确认制与本地优先不变，批量也不绕过 --yes | 无 MCP/插件市场（故意先核心闭环） |

## v1.3.0 D组追加调研：终端助手（2026-12-23）
来源：browser.search 网络+GitHub，只学机制自写，纯标准库。
| 软件 | 抽什么优点 → 实现了什么 |
|---|---|
| Gemini CLI（google-gemini/gemini-cli，Apache-2.0） | 终端 REPL+斜杠命令（/help /memory /stats…）、approval 模式、sandbox、会话恢复 → terminal REPL、/help/context/search/history/mode、只读默认+逐条确认、会话历史 jsonl |
| Claude Code / Muse | plan 只读模式、权限分级、项目上下文文件 → readonly/write 模式、collect_context（git/文件树/规则） |
| Aider / OpenCode | 终端内 /命令、repo 上下文 → /tree /git /plan、自然语言→命令建议 |
没做什么为什么：真大模型终端对话（无端点不假装，离线规则映射明说）；OS 级沙箱 Seatbelt/Docker/gVisor（跨平台纯标准库做不到，白名单+确认+只读默认替代并明说）；MCP/扩展市场、IDE 集成、yolo 自动批准（故意不做，确认制优先）；语音/多模态输入（超出本轮）。

## v1.3.0 C组追加调研：harness / 多会话 / 极简审查（2026-12-23）
来源：browser.search 广搜 6 家（网络+GitHub 页面）。只学机制/思想，
代码与中文文案全自写，不复制任何原文（含准则文本），纯标准库。
| 同类 | 抽什么优点 → 本项目落地 | 没做什么 |
|---|---|---|
| DeepSeek Harness（DSH，MIT 开发者预览；Agent=模型+Harness，工具注册表、执行前审批、追加式会话日志、fail-closed 沙箱、标准/极简等运行模式） | harness 分层：工具注册表+风险分级+统一执行入口、每次调用（含拒绝）追加记日志、沙箱不过直接拒绝 → codecore/harness.py ToolHarness + tool-log.jsonl | 插件运行时（Cordis 式全插件化）、OS 级沙箱（Landlock 等）、多轮自主工具循环未做（仍一问一答+提案） |
| karpathy-skills（multica-ai/andrej-karpathy-skills，MIT；四准则：先想后写/简洁优先/外科手术/目标可验证，单文件 CLAUDE.md+技能+Cursor 规则） | 准则可注入提示词且短小可执行 → 自写中文准则库 GUIDELINES（6 条，含安全确认），session-new --guidelines 注入系统提示 | 不复制其原文；无技能市场/插件安装机制 |
| ponytail（dietrichgebert/ponytail，MIT；YAGNI 阶梯：不需要→复用→标准库→原生→已装依赖→一行→最小实现；lite/full/ultra 分级；不砍校验/安全） | 极简阶梯写进准则库；把「查过度工程」做成可运行审查 → codecore/minimal.py（复杂度/重复/薄包装/单方法类/未用导入/疑似死代码+精简建议+评分） | 无强度分级模式；审查为规则引擎非语义，疑似项需人工确认（报告明示） |
| claw-code（ultraworkers/claw-code，Rust 终端编码 Agent；三级权限 read-only/workspace-write/danger-full-access、会话/上下文压缩、40+ 工具、doctor 自检。注：其源流与专有代码有关，只学通用机制、绝不抄代码/提示词） | 权限分级思想 → 工具风险分级 read/propose/command，command 必须确认、危险样式直接拒绝；会话持久化 | 不提供 danger-full-access 档（故意，确认制优先）；无上下文自动压缩（只给 token 估算清单） |
| opencode（anomalyco/opencode，MIT；终端 TUI、75+ 提供商+任意 OpenAI 兼容端点、Build/Plan 双模式、LSP 诊断回喂、多会话并行） | 多端点档案切换（endpoint add/use/test，use 同步现有配置）、多会话并存、会话内切端点 | 无 LSP（纯标准库做不好，宁缺毋滥）、无 TUI/客户端-服务端架构、无 MCP |
| T3 Code（pingdotgg/t3code，MIT；多 Agent 统一界面、thread 列表、每 thread 权限模式与模型切换、token/用量可见、审批流） | thread=会话：多会话列表、上下文文件清单、token 估算可见、会话导出/恢复、GUI 会话入口 | 无多 Agent 编排/远程手机审批/worktree 隔离；用量为估算非真实计费数据 |

## 本轮调研（助手五 E5，2026-12-23 晚轮：doctor+验证反馈环，不升版本）
来源：browser.search 网络横评+GitHub 公开资料，只学机制自写，纯标准库。
| 软件 | 抽什么优点 → 实现了什么 |
|---|---|
| Claude Code | 子智能体/hooks/skills/权限规则已有近似 → 本轮补验证环。没做：hooks 市场/云端 |
| Muse | OS 沙箱/工作树/并行环境 → 保持确认制+白名单。没做：OS 沙箱/工作树隔离 |
| Cursor / Copilot | 编辑器内 diff 逐行接受、云端 issue→PR、CodeQL/密钥扫描 → doctor 疑似密钥只报位置。没做：云端 PR/真 CodeQL |
| OpenCode | LSP 诊断回喂、编辑后格式化、plan 只读 → 失败摘录 feedback_for_model 回喂。没做：LSP（纯标准库做不好） |
| Cline / Kilo Code | 每步审批、Plan/Act、检查点 → verify 未 --yes 只看计划。没做：IDE 集成 |
| Aider | repo map 已有；lint/test 自动反馈环 → 受影响测试定位+确认后真跑 unittest+失败摘录。没做：自动改代码重试/自动 commit |
| Goose / Roo Code / Continue | MCP 扩展、编排子任务、混合检索（后两者已停更/只读，横评提醒）→ 不追停更项目。没做：MCP 市场/向量检索 |
| OpenHands / SWE-agent | 沙箱运行、定位→编辑→测试→重试流水线 → verification_plan 显式计划。没做：Docker 沙箱/自主重试 |
| Gemini CLI / Crush / T3 Code（横评提及） | 终端模式/切模型/多会话已有近似 → 本轮不重复 |
落地：codecore/verify_e5.py + CLI doctor/verify。
诚实短板：受影响测试为文件名/引用启发式近似非覆盖率；语法检查非 LSP/类型检查；不自动修复。

## v1.4.0 追加调研：影响面 / doctor / 密钥与忽略防护（2026-12-23 晚轮）
来源：browser.search 真实广搜 7 组（2026 编程智能体横评、GitHub 开源
智能体榜、上下文/索引/diff/检查点专题、国内三强、Zed/Kilo/Roo/Continue
与 doctor、blast radius 影响面、密钥进日志/secret scanning 专题）。
只学机制、代码全自写，纯标准库，无广告/会员/遥测。
逐家列举（搜了谁 → 抽什么 → 本轮落地/没做）：
| 同类 | 抽的优点 → 落地 | 没做什么 |
|---|---|---|
| Claude Code / Muse | 权限分级、计划模式、检查点、hooks/skills、OS 沙箱 → 确认制不变，本轮补改前体检 | hooks 市场、云端并行沙箱、OS 沙箱（明说替代边界） |
| Cursor（现 Grok Build）/ Windsurf（现 Devin Desktop）/ Copilot / Antigravity / Kiro / Zed | 编辑器内 diff 逐个审、@codebase 索引、Bugbot 审查、.cursorignore 式忽略 → .gitignore/.puppyignore 尊重 + 影响面先审后改 | Tab 补全、云端 agent、IDE 本体 |
| OpenCode / Cline / Kilo Code / Roo Code / Continue / goose / Gemini CLI / Pi / Qwen Code / Kimi Code / Mistral Vibe / mini-swe-agent | 开源 BYOK/本地模型、Plan/Act、每步审批、MCP → 本地端点与确认制不变 | MCP 市场、向量检索、停更项目不追 |
| Aider / OpenHands / Hermes Agent | repo map、lint/test 反馈环、沙箱确认策略、持久记忆 → E5 verify 已落地，本轮影响面给相关测试建议 | 自动 commit、Docker 沙箱、自主重试修复 |
| Trae / Qoder CN（原通义灵码）/ CodeBuddy / 文心快码 / CodeGeeX | 中文体验、Repo Wiki、单测 Agent、跨会话记忆、离线选项 → 中文报告+离线确定性分析 | 云端 credits/账号体系、设计稿转代码、生态绑定 |
| Open Context Engine / KlaatAI | 本地索引、审批时 blast-radius 风险、上下文可见、检查点回退 → impact 直接+间接引用+风险等级 | AST 代码图/向量/BM25 引擎（纯标准库做不好，明说文本近似） |
| impact-rs（GitHub） | 改前确定性波及分析：直接/间接调用者、相关测试、宁可多报同名并标注、无模型本地跑 → impact 二跳近似+同名多报明说 | tree-sitter 精确调用图、API/DB 触点、MCP 服务 |
| ai-harness-doctor / claw-code doctor / dario doctor | 一条命令健康报告、规则漂移审计、可粘贴自检 → doctor ok/warn/fail+修复建议 | 自动合并规则文件、联网自检 |
| leakferret / 密钥进聊天日志研究（Backslash/GitGuardian 等） | 扫密钥只报掩码、尊重 gitignore、日志是泄漏源、真泄漏先轮换 → secrets 掩码报告+.env 覆盖检查+日志扫描+敏感文件不进模型 | 联网验证密钥真伪、自动改写代码、扫 git 历史 |
落地：codecore/insight.py（impact/doctor/secrets）+ core 忽略规则与敏感
文件防护 + CLI/GUI 入口。诚实短板见 README v1.4 节。

## 本轮调研（助手四，2026-12-23 晚轮：交接/上下文包/SPEC/回滚预览，不升版）
来源：browser.search 真实广搜 4 组（2026 CLI 编程智能体横评、GitHub 开源
智能体现状、国产六强对比、worktree/上下文压缩/会话恢复专题）。只学机制、
代码全自写，纯标准库，无广告/会员/遥测。逐家列举（搜了谁→抽什么→落地/没做）：
| 同类 | 抽的优点 → 本轮落地 | 没做什么 |
|---|---|---|
| Claude Code / Muse | /rewind 检查点、plan 只读、会话恢复、worktree 隔离、上下文压缩 → rewind 回滚预览（先看 diff 再 undo）、handoff 交接报告 | OS 沙箱、worktree 并行写、自动压缩（只给 token 估算） |
| OpenCode / Aider / goose | BYOK 本地模型、undo/redo 整树快照、repo map 预算 → context-pack 预算内相关性打包（规则+地图+命中片段+省略清单） | 整树快照（含 shell 改动）、语义检索 |
| Cline / Kilo Code / Zoo Code（Roo 继任）/ Continue（已停更） | 每步审批、检查点、模式分工、Memory Bank 持久上下文 → 确认制不变，handoff 汇总待确认提案防遗漏；停更项目不追 | MCP 市场、IDE 本体、云端 credits |
| Cursor(Grok Build)/Copilot/Antigravity/Darce/T3 Code/Pi | diff 逐个审、风险评分审批、用量可见 → rewind 预览+打包 token 估算可见 | Tab 补全、云端 agent、真计费数据 |
| Trae / Qoder CN / CodeBuddy / 文心快码 Comate / Kimi Code / CodeGeeX | 中文体验、Repo Wiki、SPEC 规范驱动先计划后写、多模型切换、跨会话记忆 → spec 脚手架（验收清单可勾选，--propose 只生成提案） | 设计稿转代码、云端账号/credits、生态绑定 |
| Infinity / pcode / Mantra（worktree 专题） | 每会话隔离工作区、wrap-up 收尾清单（改动审计/状态核对/下一步）→ handoff 下一步清单 | 后台守护进程、多机远程会话 |
落地：codecore/flow_a4.py（handoff/context-pack/spec/rewind）+ CLI 入口，
独立测试 tests/test_flow_a4.py。诚实短板：相关性为命中计数近似非语义、
SPEC 为离线规则脚手架非模型生成、handoff 的 git 只读核对不含未跟踪文件
内容审查、rewind 只预览最近一次检查点（与现有 undo 范围一致）。
