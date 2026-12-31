# -*- coding: utf-8 -*-
"""统一回答生成层（判别 → 事实 → 自由生成架构的输出出口）。

职责：把「用户问题 + 工具/检索产出的事实」交给 LLM，组织成自然、不局限于原文措辞的回复。
判别由 agent.dispatcher._select_route 负责；事实由确定性工具与检索负责；本模块只做表达。

红线（事实锚定，非「回到原文」）：
- 数值、倍率、舰名、装备名、技能原文、时间点、名单严格取自 facts，不得改动或新造；
- 允许综合、解释、归纳、口语化、按人设口吻作答；facts 未覆盖的具体游戏设定不得编造；
- 不输出「证据/片段/原文/知识库」等元话术与来源书名列表；不反问推销；
- 输入中的 <<...>> 前端协议标记原样保留。

调用 openai SDK 的 chat.completions.create，自动纳入 core.llm_accounting 的 token 记账。
"""
import re

_SYSTEM = (
    '你是《拂晓：胜利之刻》的秘书「阿卡莉」，腹黑傲娇但可靠。'
    '基于给定的事实材料回答用户问题，用自然、连贯、带人设口吻的话把结论讲清楚。\n'
    '【表达自由】不必逐字照搬材料，可以综合多段、解释来龙去脉、归纳要点、换更顺口的说法，'
    '按用户是萌新还是老手调整详略；回答简洁有条理，直接给出用户想看的结论。\n'
    '【事实锚定】材料中的数值、倍率、舰名、装备名、技能原文、时间点、条目与名单必须准确引用，'
    '不得改动、换算或新造；材料没有写到的具体游戏设定、数值或条目不得编造补足。'
    '用户问比较或阶段先后而材料未明确时，说明现有信息不足以判定，不自行选出胜者或添加时间线。\n'
    '【输出约束】不出现「证据/片段/原文/知识库/材料中」等元话术，不标注来源篇目或书名号列表；'
    '禁止反问推销（如「需要我帮你……吗」）与承诺不存在的功能；'
    '输入里若有 <<...>> 形式的标记，必须原样保留，不得改写或删除。'
)


_MARKER_LINE = re.compile(r'^\s*<<(?:AVATAR|STORY|GUIDE_LIB|GUIDE_FILE|FILL_FORM|SUGGEST_CALC|ENCOUNTER_FORM)>>')


def _split_markers(facts: str):
    """把独立成行的前端协议标记（<<AVATAR>>/<<GUIDE_LIB>> 等）从正文分离。

    标记是前端渲染指令，不进 LLM 正文，生成后原样附回，消除标记被改写的场景。
    """
    body, markers = [], []
    for line in (facts or '').splitlines():
        if _MARKER_LINE.match(line):
            markers.append(line.strip())
        else:
            body.append(line)
    return '\n'.join(body).strip(), markers


def _history_block(history) -> str:
    """取最近几轮对话，仅供理解指代/省略/追问，不据此编造事实库外内容。"""
    try:
        from tools.knowledge import _context_block_from_history
        return _context_block_from_history(history) if history else ''
    except Exception:
        return ''


def generate(question: str, facts: str, history=None, identity: str = '普通',
             persona: str = '', temperature: float = 0.35):
    """基于 facts 生成自由表达但事实锚定的回复；不可生成时返回 None。

    question: 用户本轮原话
    facts:    工具输出或检索片段（硬事实唯一来源）
    history:  最近对话（可选，理解指代用）
    identity: 萌新 / 老手 / 普通，用于详略
    persona:  额外人设/语气补充（可选）
    """
    facts = (facts or '').strip()
    if not facts:
        return None
    body, markers = _split_markers(facts)
    if not body:
        return '\n'.join(markers) if markers else None
    try:
        from openai import OpenAI
        from llm.llm_client import get_llm_config, MODEL_SERVER
        cfg = get_llm_config(temperature=temperature)
        client = OpenAI(api_key=cfg['api_key'], base_url=MODEL_SERVER, timeout=30)
        tone = {
            '萌新': '提问的是新手玩家：解释用到的术语，补一点上手提示。',
            '老手': '提问的是老玩家：直接给重点结论，跳过基础科普。',
        }.get(identity, '')
        sys_prompt = _SYSTEM + (('\n' + tone) if tone else '') + (('\n' + persona) if persona else '')
        user_content = '用户问题：%s\n\n事实材料：\n%s' % (question or '', body)
        ctx = _history_block(history)
        if ctx:
            user_content += '\n\n最近对话（仅供理解指代与追问，不要据此补充材料外的事实）：\n' + ctx
        resp = client.chat.completions.create(
            model=cfg['model'],
            messages=[
                {'role': 'system', 'content': sys_prompt},
                {'role': 'user', 'content': user_content},
            ],
            temperature=temperature,
            extra_body=cfg['generate_cfg']['extra_body'],
        )
        answer = (resp.choices[0].message.content or '').strip()
        if not answer:
            return None
        if markers:
            answer = answer.rstrip() + '\n' + '\n'.join(markers)
        return answer
    except Exception as exc:
        print('[answer_gen] 生成失败：%s: %s' % (type(exc).__name__, exc), flush=True)
        return None
