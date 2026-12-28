# 更新日志

## v1.4.0（2026-12-23 晚轮：影响面/doctor/密钥扫描/忽略与敏感文件防护）
广搜 30+ 家（网络横评+GitHub+国内三强，见 RESEARCH v1.4 追加），只学机制
自写，纯标准库，无广告无会员。同期助手五 E5 的 doctor-e5/verify 保留并存，
本轮 doctor 与之分工（E5 查语法/验证环，本轮查忽略/端点/提案/密钥）。
- 新增 codecore/insight.py：impact 影响面（符号/文件→定义处、直接引用、
  导入引用、经引用文件符号的二跳间接引用、相关测试、风险等级、验证建议，
  文本近似明说同名多报/动态漏报）；doctor 健康检查（环境/索引/git/忽略
  覆盖/项目规则/端点掩码/待确认与过期提案/密钥/测试入口，ok/warn/fail+
  修复建议，只读不联网，fail 时退出码 1）；secrets 密钥扫描（sk-/AKIA/
  GitHub/Slack token/私钥头/带密码连接串/硬编码赋值，只报位置+掩码，
  .env 只报存在与忽略覆盖不读内容，会话/工具日志一并扫，高风险退出码 1）。
- 索引/文件树尊重根目录 .gitignore + .puppyignore（注释/!取反/目录//锚定/
  */** 子集，嵌套 .gitignore 不读明说）；敏感文件（.env*/私钥/credentials*/
  .ssh 等）不索引、不进 ask/会话上下文、不经 harness 工具读，旧会话与导入
  会话里的敏感上下文拦截/丢弃并报告（用户本人 read 直读不受限）。
- CLI 新增 impact/doctor/secrets；GUI 新增「改前体检」分组。
- 细节修复：非法正则友好报错（原 traceback）、无变化提案拒绝生成、
  python -m pip/ensurepip/venv 拒绝（安装请用户自己终端执行）、
  空文件行数计 0（原计 1）、本项目 .gitignore 补 .env。
- 测试新增 13 个（tests/test_v14.py）。

## v1.3.0 C组追加（2026-12-23：harness/多会话/极简审查/准则库/端点档案）
调研 DeepSeek Harness/karpathy-skills/ponytail/claw-code/opencode/T3 Code
共 6 家（见 RESEARCH v1.3 C组追加），只学机制、代码与准则文案全自写，纯标准库。
- 新增 codecore/harness.py：多会话管理（新建/列表/上下文文件清单/token 估算/
  导出恢复/删除确认，导出不含密钥、导入剥离密钥且越界上下文丢弃报告）、
  会话内提问（准则+项目规则+上下文注入，失败诚实报错）、工具调用 harness
  （注册表+read/propose/command 风险分级，写仍只生成提案，命令白名单+危险
  样式拒绝+必须确认+超时，执行日志 tool-log.jsonl 含拒绝记录）、
  中文编码准则库 6 条（先想后写/简洁优先/极简阶梯/外科手术/目标可验证/
  安全确认，可注入提示词）、多端点档案（add/list/use/test/remove，key 掩码、
  use 同步现有配置、test 真请求 /models 失败诚实报错）。
- 新增 codecore/minimal.py：极简审查（Python ast：长函数/多参数/深嵌套/多分支/
  薄包装/单方法类/未用导入/裸 except；通用：重复块/疑似死代码/长文件/长行/
  TODO）+ 精简评分与优先行动建议，只建议绝不自动改删。
- CLI 新增 session-*/tools/tool/tool-log/minimal/guidelines/endpoint；
  GUI 新增「多会话/极简审查/准则库」分组（新建/列表/审查/准则/测试端点）。
- 测试新增 23 个（tests/test_v13.py）。

## v1.3.0 D组追加（2026-12-23：终端助手模式）
- 新增独立模块 codecore/terminal.py：项目上下文收集（git 分支/脏文件/最近提交、文件树、语言统计、项目规则）；自然语言→命令建议（规则映射，删除/推送/安装等高风险意图直接拦截不生成命令）；确认才执行且仍走白名单；会话历史 jsonl（可检索）；斜杠命令 /help /context /tree /git /search /plan /suggest /run /history /mode /exit；沙箱式只读默认（write 模式需 --yes 切换，写类意图只读下拒绝执行）。
- CLI：terminal（交互 REPL）/ context / suggest "<需求>" [--yes]。测试新增 12 个。
- 诚实标注：建议是离线规则非大模型理解；非 OS 级沙箱（无 Seatbelt/Docker）。

## v1.2.0（2026-12-22 晚上轮）
项目规则 + 仓库地图 + 多文件批量提案。调研 AGENTS.md 开放标准/Cursor/
Copilot/Cline/Aider repo map/Claude Code/Codex/OpenCode 等（见 RESEARCH
v1.2 追加），只学机制自写，纯标准库。
- 项目规则：自动读 AGENTS.md/CLAUDE.md/CONVENTIONS.md/.puppy-code/rules.md/
  .github/muse-instructions.md/.cursor/rules/*.mdc（只读、限长、跳符号
  链接），plan 列出、ask 注入模型上下文；CLI rules [--full]，GUI「项目规则」。
- 仓库地图 repo-map：符号定义+跨文件引用次数排序、--focus 加权、
  --max-chars 预算截断（引用计数近似，非 tree-sitter/PageRank，诚实标注）；
  ask 上下文自动带地图；GUI「仓库地图」。
- 多文件批量提案 apply-batch：整批先校验（全 pending/路径不重复/文件未被
  改动）任一不过整批拒绝不写任何文件，通过后整批检查点写入，undo 整批
  回滚；仍须 --yes 确认，确认制不变。
- 测试 41 → 46。

## v1.1.0（2026-12-22）
智能体团队模式。调研 hermes-agent/AutoGPT/CrewAI/AutoGen/OpenHands/MetaGPT/
LangGraph 共 7 家（见 RESEARCH.md v1.1 追加），只学优点自写，纯标准库。
- 四角色分工：规划（拆解+并行只读摸底）/执行（只生成提案，绝不自动落盘）/
  审查（diff 风险规则：改动行数/敏感路径/密钥样式/危险代码→low/medium/high）/
  测试（找测试文件+验证命令建议，不自动运行）
- 目标→子任务清单（依赖 DAG、负责角色、只读/写标记、拓扑分层、环检测）→
  无依赖只读子任务线程池真并行（记录并行峰值）→结果汇总→执行提案走现有
  提案/确认/检查点/undo 机制→审查→测试建议
- 状态流转 待办/进行/待确认/完成/失败；提案确认/拒绝后 team-status 自动同步；
  运行记录落盘 .puppy-code/team-runs.json，可导出 JSON（沙箱校验路径）
- 无模型端点：离线规则拆解并明说非 AI，执行角色不假装写代码（可给明确
  --file/--search/--replace 生成提案）；配端点：规划/执行真请求模型，
  失败诚实报错不降级；模型拆解的只读约束强制校验（非执行角色一律只读）
- CLI 新增 team-plan/team-run/team-list/team-status/team-export/team-review
- GUI 分组面板（搜索与问答/智能体团队/提案与命令/模型端点）+ 团队入口
  （拆解/运行/导出 JSON）+ 深/浅色主题切换（配色一致）
- 测试 26→41（新增 tests/test_team.py 15 个：拆解/依赖环/真并行/提案不落盘/
  状态同步/审查规则/JSON 导出沙箱/模型端点真请求/断连诚实报错/CLI 全流程）

### 路线（未做，诚实标注）
- v1.3：语义索引（本地 embedding 可选）、团队断点续跑/重试（多文件批量确认已于 v1.2 落地）
- v1.3：git 工作树隔离的并行写任务、测试失败自动回喂模型修复

## v1.0.0（2026-12-22）
首版。AI 编程智能体，纯标准库 + tkinter，无广告无会员。
- 代码库索引（忽略 .git/node_modules 等、>1MB 与二进制跳过）、文件树、语言/符号统计
- 全文搜索（支持正则）、符号搜索、按行读文件、离线结构解释、只读计划草稿
- 编辑提案：替换/整文件写入生成 unified diff，未确认绝不写入；提案过期防覆盖；
  写入前检查点 + undo 回滚；拒绝提案
- 路径沙箱：防 ../、绝对路径外逃、符号链接穿越
- 命令：白名单 + 无 shell + 禁元字符 + 超时 + 必须确认（python -c/git push/rm/curl 拒绝）
- OpenAI 兼容端点配置（Ollama/LM Studio/云端），key 掩码显示、不进会话记录；
  模型 SEARCH/REPLACE 回复解析为提案；无端点诚实提示 + 离线规则模式
- 会话记录（.puppy-code/session.jsonl）、CLI 全命令、中文 GUI（文件树/搜索/问答/
  提案 diff/确认写入/回滚/白名单命令/端点配置，状态栏明示离线或模型模式）


## 本轮优化（2026-12-23 助手五 E5，不升版本号）
- 新增独立模块 codecore/verify_e5.py：doctor 只读自检（python/git/规则文件/测试/ast 语法/疑似密钥只报位置且排除测试夹具/大文件）、impacted_tests 受影响测试启发式定位、verification_plan 只读计划、run_verification 确认后真跑 unittest 并摘录失败行供回喂；CLI doctor-e5/verify（doctor 已有并发实现故避让改名）（未 --yes 只看计划）。
- 诚实标注：启发式近似非覆盖率、非 LSP、不自动改代码；无广告无捆绑；调研见 RESEARCH.md E5 节。

## 本轮优化（2026-12-23 助手四，不升版本号）
- 新增独立模块 codecore/flow_a4.py：handoff 交接报告（git 只读核对/待确认
  提案/最近活动/下一步清单）、context-pack 上下文打包（预算内相关性排序，
  规则+仓库地图+命中片段，敏感文件不进包，省略清单+token 估算）、
  spec SPEC 脚手架（目标→可能涉及文件→验收清单，--propose 只生成提案
  不落盘）、rewind 回滚预览（只读看 undo 会恢复什么，含备份缺失警告）。
  CLI 新增 handoff/context-pack/spec/rewind；全部只读，确认制与危险命令
  白名单拦截不放松。调研见 RESEARCH.md 助手四节。
- 测试新增 10 个（tests/test_flow_a4.py）。
