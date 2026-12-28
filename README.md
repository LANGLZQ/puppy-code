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
python puppy_code.py --root ./myproj session-new "改 greet" --file app.py --guidelines 简洁优先,极简阶梯
python puppy_code.py --root ./myproj session-list / session-show <id>  # 上下文清单+token估算
python puppy_code.py --root ./myproj minimal          # 极简审查精简报告
python puppy_code.py --root ./myproj guidelines       # 中文编码准则库
python puppy_code.py --root ./myproj impact greet     # 影响面：直接+间接引用/相关测试/风险
python puppy_code.py --root ./myproj doctor           # 健康检查（只读，fail 退出码1）
python puppy_code.py --root ./myproj secrets          # 密钥扫描（只报位置+掩码）
python puppy_code.py endpoint add 本地 --base-url http://localhost:11434/v1 --model qwen2.5-coder
python puppy_code.py endpoint use 本地 && python puppy_code.py endpoint test 本地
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

## 终端助手模式（v1.3 D组）
```bash
python puppy_code.py --root ./myproj terminal   # 交互：只读默认，/help 看斜杠命令
python puppy_code.py --root ./myproj context    # git 状态/文件树/语言统计
python puppy_code.py --root ./myproj suggest "跑测试"        # 只建议不执行
python puppy_code.py --root ./myproj suggest "跑测试" --yes  # 确认后白名单执行
```
自然语言（跑测试/git 状态/搜索 X…）→命令建议，逐条确认才跑；删除/推送/安装等高风险意图直接拦截。
诚实标注：离线规则映射不是大模型；只读默认+白名单不是 OS 级沙箱。

## 多会话 / 工具 harness / 极简审查（v1.3 C组）
多会话并存（每会话独立上下文文件清单、消息、准则、端点档案），`session-show`
看每文件字数与 token 估算（估算非精确分词），可导出/恢复 JSON（不含密钥）。
工具 harness 统一入口：读类直接执行、写类只生成提案、命令类白名单+危险样式
拒绝+必须 `--yes` 确认+超时，每次调用（含被拒绝）记入 `.puppy-code/tool-log.jsonl`。
`minimal` 极简审查查复杂度/重复/过度抽象并给精简建议与评分，只建议不自动改删，
「疑似」项可能误报需人工确认。准则库 6 条自写中文准则可注入会话提示词。
端点档案可存多个 OpenAI 兼容端点随时切换，`endpoint test` 真请求 `/models`
验证、连不上诚实报错。诚实短板：无多轮自主工具循环、无 LSP、无上下文自动压缩。

## Doctor 与验证反馈环（E5 本轮）
`python puppy_code.py --root . doctor-e5`（避让并发 doctor）（只读自检）；`python puppy_code.py --root . verify --changed app.py`（只看受影响测试计划），加 `--yes` 才真跑并给出失败摘录供修复回喂。启发式定位为近似，非覆盖率分析。

## 改前体检：影响面 / doctor / 密钥扫描（v1.4）
`impact <符号或文件>` 改之前先看波及范围：定义处、直接/导入引用、经引用
文件符号的二跳间接引用、相关测试与风险等级（文本引用近似：同名多报、
动态调用漏报，报告里明说）。`doctor` 只读自检环境/索引/git/忽略覆盖/
项目规则/端点（掩码）/过期提案/密钥/测试入口并给修复建议；与 E5 的
`doctor-e5`（语法自检）+ `verify`（受影响测试验证环）分工并存。
`secrets` 扫疑似硬编码密钥，只报位置与掩码预览、完整密钥不显示，`.env`
只报存在与是否被忽略覆盖（不读内容），会话/工具日志一并扫。
索引与文件树尊重根目录 `.gitignore`/`.puppyignore`；敏感文件
（`.env*`/私钥/`credentials*`/`.ssh` 等）不索引、不发给模型、不经工具读。
诚实短板：影响面非调用图（无 tree-sitter/LSP）、密钥扫描为规则版非全覆盖、
忽略规则只读根目录两文件且为子集语义。

## 交接 / 上下文包 / SPEC / 回滚预览（助手四本轮，不升版）
```bash
python puppy_code.py --root . handoff                 # 交接报告（只读）
python puppy_code.py --root . context-pack greet --budget 6000  # 预算内上下文包
python puppy_code.py --root . spec "给 greet 加校验" --propose  # SPEC 脚手架（只生成提案）
python puppy_code.py --root . rewind                  # 回滚预览（只读，undo --yes 才真回滚）
```
相关性为命中计数近似（非语义检索），SPEC 为离线规则脚手架（非模型生成），
token 为估算；敏感文件不进上下文包。详见 RESEARCH.md 助手四节。
