# 回答生成架构改造 SPEC

> 本文档定义从「规则优先、原文直出、受限摘抄」到「**LLM 判别 + 事实锚定的自由生成**」的架构换轨。
> 本文件是本次改造的规格说明；改造落地后同步修订权威 SPEC `README.md` 的对应原则。

## 1. 改造目标

用户口径：当前回答太死板，从架构上改为「先用 LLM 判别，生成的回复不限于原文」。

拆解为三条可验证目标：

1. **判别前置**：每轮输入先由 LLM 判别意图与所需事实来源，业务前置闸不再短路抢答（仅安全守卫、会话状态机、精确 UI 指令保留确定性）。
2. **生成自由**：最终回复由 LLM 组织表达，不再逐字摘抄原文、不再重新措辞即被判错；允许综合多段、解释、口语化、按人设口吻作答。
3. **事实锚定**：硬事实（数值、倍率、舰名、装备名、技能原文、时间点、名单）必须来自工具产出或检索片段，不得凭空捏造库中不存在的具体数值或条目。这是生成层的输入约束，不是「回到原文」的折中。

## 2. 现状根因（三层枷锁）

| 层 | 落点 | 枷锁 |
|---|---|---|
| 判别被架空 | `core/route_dispatch.py:67-80` 前置闸默认 `gate` 短路；`web_app.py:2705-2776` 顶层硬拦截；`agent/dispatcher.py:408-466` 多处确定性拦截 | LLM 只拿到「剩下的」输入 |
| 工具原文直出 | `agent/dispatcher.py:8-13,301-339`、`agent/tool_adapter.py:7-8`、`agent/skill_pack.py:23-24`（`OUTPUT_VERBATIM`） | 数据类工具结果逐字返回，永不回灌 LLM |
| 受限摘抄 + 重复兜底 | `core/calc_flow.py:1878-1925` 约 50 条禁令 prompt、`:1689-1734` `_verify_guide_answer` 二次校对、`:1943-1945` 后处理链、`web_app.py:3042-3108` 技能原文强制追加与 `_strip_*` | 把模型约束成「片段摘抄器」，任何发挥都被删改 |

## 3. 目标架构：两段式 LLM

```
用户输入
   │
   ▼
[安全守卫 / 会话状态机 / 精确 UI 指令]   ← 确定性，不进 LLM（安全与协议边界）
   │
   ▼
① LLM 判别层  agent/dispatcher._select_route
   │   intent + tool_name + arguments（沿用现有 function calling）
   ▼
② 事实层      确定性工具 / 向量+BM25 检索（逻辑与数值口径不动）
   │   facts = 工具输出 / 检索片段（结构化事实 + 原文）
   ▼
③ LLM 生成层  agent/answer_gen.generate（新增，统一出口）
   │   输入：问题 + facts + 上下文 + 人设 → 自由组织的回复
   ▼
[标记保全 / 安全审查]   ← 仅保留前端协议标记与安全兜底
   │
   ▼
最终回复
```

设计要点：

- **唯一生成出口**：`通用工具/agent/answer_gen.py` 的 `generate(question, facts, history, identity, persona)`，攻略问答、数据工具、散落生成点全部接入，消除多处各自为政的受限 prompt。
- **判别与生成分离**：判别层只输出结构化决策（不生成文案）；生成层只负责把事实变成自然回复（不重新决定路由）。沿用现有 `_select_route`，不另起炉灶。
- **事实层的确定性不动**：计算公式、概率查表、名称归一化、检索召回排序全部保持原样，数值准确性由工具保证，不由 LLM 保证。

## 4. 分层职责与红线

### 4.1 保留确定性（不进 LLM）
- 安全守卫：`agent/guard.py`（其他游戏、违规、越界、质疑撤回、状态机续接）、`web_app._audit_llm_reply`、`core.boundary`。
- 前端协议：`<<AVATAR>>`/`<<STORY>>`/`<<SALVAGE_HL>>`/`<<GUIDE_FILE>>`/`<<GUIDE_LIB>>`/`<<FILL_FORM>>`/`<<SUGGEST_CALC>>`/`<<ENCOUNTER_FORM>>` 标记、面板弹窗、表单触发、精确菜单指令（如单字「活动」）。
- 事实生产：全部 `tools/*.py`、`core/formula_engine.py`、`core/calc_flow.py` 的计算分支。

### 4.2 生成层红线（写进 prompt）
1. 数值、倍率、舰名、装备名、技能原文、时间点、名单严格取自 facts，不得改动或新造。
2. 允许对 facts 做综合、解释、归纳、口语化改写、按人设口吻表达；facts 未覆盖的具体游戏设定不得编造。
3. 不输出「证据/片段/原文/知识库」等元话术与来源书名列表；不反问推销、不承诺不存在的功能。
4. 输入中的 `<<...>>` 协议标记原样保留。

### 4.3 明确删除的旧机制
- `_verify_guide_answer` 二次校对器（生成层已事实锚定，校对器是重复枷锁）。
- `_guide_qa_uncached` 的摘抄禁令长 prompt。
- `web_app.py` 的「技能原文强制追加」与针对摘抄偏差的 `_clean_guide_meta`/`_focus_guide_answer`/`_filter_conjunctive_entities` 清洗链。
- `OUTPUT_VERBATIM`「原文直出、永不回灌」口径。

## 5. 改造落点清单

| 序 | 文件 | 改动 |
|---|---|---|
| 1 | `通用工具/agent/answer_gen.py`（新增） | 统一生成层，事实锚定 + 自由表达 |
| 2 | `core/route_dispatch.py` | 前置闸默认让位 LLM 判别（`prior`），保留 `gate` 仅作排障开关 |
| 3 | `agent/dispatcher.py` | `_execute` 与检索分支改调 `answer_gen.generate`；`_select_route` 保持判别职责 |
| 4 | `core/calc_flow.py` | `_guide_qa_uncached` 换用 `answer_gen`；`_ship_use_llm_summary`、`_cmp_llm_analogy` 接入统一生成层 |
| 5 | `core/boss_guide.py` | `build_advice` 接入统一生成层 |
| 6 | `用户端特用/web_app.py` | 收敛顶层业务拦截；删除原文强制追加与摘抄偏差清洗；保留标记还原与安全审查 |
| 7 | `agent/skill_pack.py`、`agent/tool_adapter.py`、`agent/prompts.py` | 同步「判别 + 生成」口径注释，移除「原文直出」表述 |
| 8 | `README.md` | §1 核心原则、§4 改动规范、§9.1 攻略检索口径换轨 |

## 6. 验收口径

- 编译：`compileall` 全通过。
- 事实抽查：数值计算、技能倍率、名单、时间点类问题，回复中的硬事实与 `tool_outputs` 一致，无新造数值。
- 表达抽查：同一攻略问题不再逐字照搬原文，能综合多段并用自然口吻作答；不出现「片段中/证据显示」等元话术。
- 协议抽查：`<<...>>` 标记、面板弹窗、表单、活动列表、安全拦截行为不变。
- 云端：重建容器后首页与 `/api/auth/status` 正常，实测一轮对话。
