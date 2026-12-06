"""输出校验：结构、牌数、点数守恒。

校验失败不阻断输出（写文件仍然完成），但会把问题回报给界面，方便判断
协议改版或特殊玩法导致的偏差。
"""

from __future__ import annotations

import json
from collections import Counter

from .ir import Game
from .tiles import base_mjai

_MJAI_TYPES = {
    "start_game", "start_kyoku", "end_kyoku", "end_game",
    "tsumo", "dahai", "chi", "pon", "daiminkan", "ankan", "kakan",
    "dora", "reach", "reach_accepted", "hora", "ryukyoku",
}
_VALID_TILES = {
    *[f"{n}m" for n in range(1, 10)],
    *[f"{n}p" for n in range(1, 10)],
    *[f"{n}s" for n in range(1, 10)],
    "E", "S", "W", "N", "P", "F", "C",
    "5mr", "5pr", "5sr",
}


def _valid_mjai(tile: str) -> bool:
    return tile in _VALID_TILES


def validate_game(game: Game) -> tuple[list[str], list[str]]:
    """校验 IR 本身。返回 (errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = list(game.warnings)

    if not game.kyokus:
        errors.append("没有解析出任何一局")
        return errors, warnings
    if len(game.final_scores) != 4:
        errors.append(f"最终分数应有 4 项，实际 {len(game.final_scores)}")

    for idx, k in enumerate(game.kyokus, 1):
        label = f"第{idx}局({k.label})"
        if len(k.scores) != 4:
            errors.append(f"{label} 起始分数不是 4 项")
        if len(k.tehais) != 4 or any(len(h) != 13 for h in k.tehais):
            errors.append(f"{label} 起始手牌不是 4×13 张")
        if not k.dora_markers:
            warnings.append(f"{label} 缺少宝牌指示牌")
        if k.result is None:
            errors.append(f"{label} 缺少结束记录")

        # 起手 52 张里同种牌不得超过 4；同时检查所有事件牌码合法性。
        # 注意：不能把「手牌快照 + 后续摸打」简单累加，同一张牌会重复出现。
        counter: Counter[str] = Counter()
        for hand in k.tehais:
            for tile in hand:
                if tile != "?":
                    counter[base_mjai(tile)] += 1
        overflow = [f"{tile}×{n}" for tile, n in counter.items() if n > 4]
        if overflow:
            errors.append(f"{label} 起手同种牌超过 4 张：{', '.join(overflow[:6])}")
        all_tiles = [t for h in k.tehais for t in h]
        for event in k.events:
            for key in ("pai", "dora_marker"):
                if isinstance(event.get(key), str):
                    all_tiles.append(event[key])
            all_tiles.extend(t for t in event.get("consumed") or [] if isinstance(t, str))
        bad = sorted({t for t in all_tiles if t not in ("?",) and not _valid_mjai(t)})
        if bad:
            errors.append(f"{label} 出现无法识别的牌码：{', '.join(bad[:8])}")

        result = k.result or {}
        delta = list(result.get("delta") or [])
        if len(delta) == 4 and any(delta):
            expected = [k.scores[i] + delta[i] for i in range(4)]
            if k.result_scores and k.result_scores != expected:
                warnings.append(
                    f"{label} 点数变化与记录分数不一致（按记录分数为准）"
                )

    return errors, warnings


def validate_outputs(outputs: dict[str, str],
                     game: Game) -> tuple[list[str], list[str]]:
    """校验生成的文件文本。返回 (errors, warnings)。"""
    errors: list[str] = []
    warnings: list[str] = []

    if "game.mjson" in outputs:
        lines = [ln for ln in outputs["game.mjson"].splitlines() if ln.strip()]
        events = []
        for line_no, line in enumerate(lines, 1):
            try:
                events.append(json.loads(line))
            except ValueError as exc:
                errors.append(f"game.mjson 第 {line_no} 行不是合法 JSON：{exc}")
        types = [e.get("type") for e in events if isinstance(e, dict)]
        unknown = [t for t in types if t not in _MJAI_TYPES]
        if unknown:
            errors.append(f"game.mjson 含未知事件类型：{sorted(set(unknown))}")
        if types and types[0] != "start_game":
            errors.append("game.mjson 首个事件不是 start_game")
        if types and types[-1] != "end_game":
            errors.append("game.mjson 末个事件不是 end_game")
        starts = sum(1 for t in types if t == "start_kyoku")
        ends = sum(1 for t in types if t == "end_kyoku")
        if starts != len(game.kyokus) or ends != len(game.kyokus):
            errors.append(f"game.mjson 局数不匹配（start={starts} end={ends}）")
        for e in events:
            if isinstance(e, dict) and e.get("type") == "start_kyoku":
                tehais = e.get("tehais") or []
                if len(tehais) != 4 or any(len(h) != 13 for h in tehais):
                    errors.append("game.mjson 的 start_kyoku.tehais 不是 4×13")

    if "tenhou6.json" in outputs:
        try:
            obj = json.loads(outputs["tenhou6.json"])
        except ValueError as exc:
            errors.append(f"tenhou6.json 不是合法 JSON：{exc}")
        else:
            log = obj.get("log") or []
            if len(log) != len(game.kyokus):
                errors.append(f"tenhou6.json 局数 {len(log)} 与牌谱 {len(game.kyokus)} 不一致")
            for i, hand in enumerate(log, 1):
                if not isinstance(hand, list) or len(hand) != 17:
                    errors.append(f"tenhou6.json 第 {i} 局不是 17 槽数组")
                    continue
                for seat in range(4):
                    hai = hand[4 + seat * 3]
                    if not isinstance(hai, list) or len(hai) != 13:
                        errors.append(f"tenhou6.json 第 {i} 局玩家 {seat} 起手不是 13 张")

    if "native.json" in outputs:
        try:
            json.loads(outputs["native.json"])
        except ValueError as exc:
            errors.append(f"native.json 不是合法 JSON：{exc}")

    return errors, warnings
