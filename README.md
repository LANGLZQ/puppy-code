# 小狗编程 puppy-code

AI 编程智能体（本地优先）：索引你的代码库、全文/符号搜索、读文件、生成编辑提案（diff）、
你确认后才写文件/跑命令，路径沙箱防穿越，命令白名单+超时，会话全记录。
支持任意 OpenAI 兼容端点（Ollama / LM Studio / 本地或云端 API）；没配端点时诚实提示，
走离线规则模式（搜索/结构解释/计划草稿），绝不假装 AI 回答。
无广告、无会员、无弹窗、无账号，纯标准库 + tkinter，数据全在本机。

## 用法
```bash
python puppy_code.py                       # 图形界面（中文）
python puppy_code.py --root ./myproj index # 索引代码库
python puppy_code.py --root ./myproj tree
python puppy_code.py --root ./myproj explain          # 离线解释结构
python puppy_code.py --root ./myproj search greet     # 全文搜索（--regex 正则）
python puppy_code.py --root ./myproj symbol greet     # 符号搜索
python puppy_code.py --root ./myproj read app.py --start 1 --end 40
python puppy_code.py --root ./myproj plan "给 greet 加参数校验"   # 只读计划
python puppy_code.py --root ./myproj ask "greet 在哪定义"          # 问模型/离线
python puppy_code.py --root ./myproj propose-replace app.py hello 你好
python puppy_code.py --root ./myproj proposals        # 看提案
python puppy_code.py --root ./myproj diff <提案id>
python puppy_code.py --root ./myproj apply <提案id> --yes   # 确认写入（无 --yes 拒绝）
python puppy_code.py --root ./myproj undo --yes             # 回滚到检查点
python puppy_code.py --root ./myproj run --yes -- python -m unittest  # 白名单命令
python puppy_code.py --root ./myproj history          # 会话记录
python puppy_code.py --root ./myproj team-plan "给 greet 加参数校验"   # 团队拆解（只拆不执行）
python puppy_code.py --root ./myproj team-run "把 hello 改成你好" --file app.py --search hello --replace 你好
python puppy_code.py --root ./myproj team-list        # 团队运行记录
python puppy_code.py --root ./myproj team-status <运行id>   # 状态（同步提案确认结果）
python puppy_code.py --root ./myproj team-export <运行id> record.json  # 导出 JSON
python puppy_code.py --root ./myproj team-review <提案id>   # 审查 diff 风险
python puppy_code.py --root ./myproj rules --full          # 项目规则 AGENTS.md 等
python puppy_code.py --root ./myproj repo-map --focus greet  # 仓库地图（引用热度）
python puppy_code.py --root ./myproj apply-batch <id1> <id2> --yes  # 多文件批量确认
```

## 智能体团队模式（v1.1）
四角色：**规划**把目标拆成子任务清单（依赖/负责角色/只读或写标记），无依赖的
只读子任务（搜索/符号/读文件）线程池真并行、结果汇总；**执行**基于汇总生成
编辑提案——走原提案机制，**绝不自动落盘**，仍需你看 diff 确认；**审查**查提案
diff 风险（改动行数/敏感路径/密钥样式/危险代码）；**测试**找相关测试并给
验证命令建议（不自动跑）。子任务状态：待办/进行/待确认/完成/失败，运行记录
可导出 JSON。没配模型端点时是离线规则拆解并明说非 AI，执行角色不假装写代码
（给 `--file/--search/--replace` 明确替换即可生成提案）；配了本地端点
（Ollama/LM Studio 等）规划与执行真请求模型，失败诚实报错。GUI 有团队面板
与深/浅色切换。

## 配置模型端点（可选）
```bash
# Ollama 本地
python puppy_code.py config set --base-url http://localhost:11434/v1 --model qwen2.5-coder
# LM Studio 本地
python puppy_code.py config set --base-url http://localhost:1234/v1 --model local-model
# 云端 OpenAI 兼容 API
python puppy_code.py config set --base-url https://api.openai.com/v1 --model gpt-4o-mini --api-key sk-...
python puppy_code.py config show   # key 只显示掩码
```
配置存 `~/.puppy-code/config.json`（可用环境变量 `PUPPY_CODE_HOME` 改），不进会话记录。
模型回复里的 `FILE:/SEARCH/REPLACE` 块只会变成提案，仍需你看 diff 确认才写入。

## 安全模型
- 沙箱：所有路径 resolve 后必须在工作区内，`../`、绝对路径外逃、符号链接穿越一律拒绝。
- 写文件唯一通道：提案 → diff → 显式确认；文件被改过则提案作废防覆盖；写入前存检查点可回滚。
- 命令：白名单程序（python/git 只读子命令/echo/ls 等）+ 无 shell + 禁元字符 + 超时（默认30s，上限120s）
  + 必须确认。`python -c`、`git push`、`rm`、`curl` 等直接拒绝。
- 状态存工作区 `.puppy-code/`（提案/检查点/会话 jsonl），索引时自动忽略。

## 与小狗系列联动
- 小狗 AI：本地模型端点可直接填给本软件当编程模型。
- 小狗技能库：技能全文可作提问上下文（ask --file 附带）。
- 小狗工作台：可把本软件加入模块入口。

## 项目规则 / 仓库地图 / 批量提案（v1.2）
自动读仓库的 `AGENTS.md`（开放标准）/`CLAUDE.md`/`CONVENTIONS.md`/
`.cursor/rules/*.mdc` 等规则文件，plan 列出、ask 注入上下文；`repo-map`
按符号跨文件引用热度在字数预算内给结构图（引用计数近似，非 PageRank）；
`apply-batch` 多文件提案整批校验后一次确认写入，任一过期整批拒绝不写，
`undo` 整批回滚。

## 诚实短板
无语义/向量索引（全文+符号正则）、无多轮工具调用循环（模型一问一答+提案解析）、
团队为单进程线程并行（只读）而非工作树隔离多智能体、离线执行角色不能凭空写代码、
审查为规则引擎非语义审查、仓库地图为引用计数近似（非 tree-sitter）、
无断点续跑、无 LSP/补全、命令白名单偏保守（故意的）、
GUI 未真机验证（Xvfb 冒烟通过）。
详见 RESEARCH.md「没做什么」与 CHANGELOG 路线。
