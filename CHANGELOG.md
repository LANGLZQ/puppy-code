# 更新日志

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

