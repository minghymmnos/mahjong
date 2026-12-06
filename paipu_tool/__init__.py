"""雀魂牌谱 -> 通用 JSON 转换工具（仅四人麻将，零第三方依赖）。

输出格式：
  * MJAI NDJSON (.mjson)      —— Mortal / mjai-reviewer / akochan 通用事件流
  * 天凤 tenhou.net/6 JSON    —— 天凤牌谱编辑器 / Naga / amae-koromo
  * 雀魂原生 JSON (native)    —— GetPaipuJSON.js 风格无损归档
"""

from __future__ import annotations

__version__ = "1.0.0"


class ConvertError(RuntimeError):
    """转换链路中任何可预期、需要展示给用户的失败。"""


class OnlyFourPlayer(ConvertError):
    """牌谱不是四人麻将。"""
