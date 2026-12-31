# -*- coding: utf-8 -*-
"""agent 包：两段式「LLM 判别 → 确定性工具取事实 → LLM 统一生成」。

- dispatcher._select_route 只做判别（选工具 + 抽参数），不生成文案；
- 工具确定性执行产出事实，answer_gen.generate 基于事实组织自然、不局限于原文的回复；
- 前端协议标记（<<AVATAR>> 等）与状态机表单原文直出，不进生成层；
- 由 core/route_dispatch.py 按 AKALI_ROUTE_MODE 开关启用；默认 agent。
"""
