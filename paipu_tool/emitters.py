"""三种输出格式 + 对局摘要。

  * native.json  雀魂原生 JSON（GetPaipuJSON.js 风格），无损
  * game.mjson   MJAI NDJSON，每行一个事件
  * tenhou6.json 天凤 tenhou.net/6 牌谱 JSON
  * meta.json    转换摘要（始终生成，不属于三种选项）
"""

from __future__ import annotations

import json
from typing import Any

from .ir import Game, game_summary
from .tiles import mjai_to_tenhou, tenhou_sort_key

FORMAT_NATIVE = "native"
FORMAT_MJAI = "mjai"
FORMAT_TENHOU = "tenhou6"
ALL_FORMATS = (FORMAT_MJAI, FORMAT_TENHOU, FORMAT_NATIVE)
FORMAT_LABELS = {
    FORMAT_MJAI: "MJAI (.mjson)",
    FORMAT_TENHOU: "天凤 tenhou.net/6 JSON",
    FORMAT_NATIVE: "雀魂原生 JSON (无损)",
}
FORMAT_FILENAMES = {
    FORMAT_MJAI: "game.mjson",
    FORMAT_TENHOU: "tenhou6.json",
    FORMAT_NATIVE: "native.json",
}

# MJAI 标准事件允许出现的键
_MJAI_KEYS = {
    "start_game": {"type", "id", "names"},
    "start_kyoku": {"type", "bakaze", "kyoku", "honba", "kyotaku", "oya",
                    "scores", "dora_marker", "tehais"},
    "end_kyoku": {"type"},
    "end_game": {"type", "scores"},
    "tsumo": {"type", "actor", "pai"},
    "dahai": {"type", "actor", "pai", "tsumogiri"},
    "chi": {"type", "actor", "target", "pai", "consumed"},
    "pon": {"type", "actor", "target", "pai", "consumed"},
    "daiminkan": {"type", "actor", "target", "pai", "consumed"},
    "ankan": {"type", "actor", "consumed"},
    "kakan": {"type", "actor", "pai", "consumed"},
    "dora": {"type", "dora_marker"},
    "reach": {"type", "actor"},
    "reach_accepted": {"type", "actor"},
    "hora": {"type", "actor", "target", "pai"},
    "ryukyoku": {"type"},
}


def _clean_event(event: dict) -> dict:
    allowed = _MJAI_KEYS.get(event.get("type"))
    if not allowed:
        return {"type": str(event.get("type"))}
    return {k: v for k, v in event.items() if k in allowed}


def emit_native(native: dict) -> str:
    """雀魂原生 JSON：原样美化输出，不做任何字段裁剪。"""
    return json.dumps(native, ensure_ascii=False, indent=2) + "\n"


def emit_mjai(game: Game, perspective: int | None = None) -> str:
    """MJAI NDJSON。perspective=None 表示全知牌谱（所有手牌可见）。"""
    lines: list[dict] = [{
        "type": "start_game",
        "id": 0 if perspective is None else perspective,
        "names": game.names,
    }]

    for k in game.kyokus:
        tehais = [list(hand) for hand in k.tehais]
        if perspective is not None:
            tehais = [list(hand) if i == perspective else ["?"] * 13
                      for i, hand in enumerate(tehais)]
        lines.append({
            "type": "start_kyoku",
            "bakaze": k.bakaze,
            "kyoku": k.kyoku,
            "honba": k.honba,
            "kyotaku": k.kyotaku,
            "oya": k.oya,
            "scores": list(k.scores),
            "dora_marker": k.dora_markers[0] if k.dora_markers else "?",
            "tehais": tehais,
        })
        for event in k.events:
            clean = _clean_event(event)
            if perspective is not None and clean.get("type") == "tsumo":
                if clean.get("actor") != perspective:
                    clean["pai"] = "?"
            lines.append(clean)
        lines.append({"type": "end_kyoku"})

    lines.append({"type": "end_game", "scores": list(game.final_scores)})
    return "".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n"
                   for x in lines)


# ---------------------------------------------------------------------------
# 天凤 tenhou.net/6
# ---------------------------------------------------------------------------

def _nums(tiles: list[str]) -> list[int]:
    return [mjai_to_tenhou(t) for t in tiles]


def _sorted_nums(tiles: list[str]) -> list[int]:
    return sorted(_nums(tiles), key=tenhou_sort_key)


def _naru_string(event: dict) -> str | None:
    """副露/杠事件 -> tenhou JSON 的 naki 字符串。"""
    kind = event["type"]
    pai = mjai_to_tenhou(event.get("pai", "?"))
    consumed = _sorted_nums(event.get("consumed") or [])
    rel = (int(event.get("target", 0)) - int(event.get("actor", 0))) % 4
    if kind == "chi":
        c = (consumed + [pai, pai])[:2]
        return f"c{pai}{c[0]}{c[1]}"
    if kind == "pon":
        c = (consumed + [pai, pai])[:2]
        if rel == 3:
            return f"p{pai}{c[0]}{c[1]}"
        if rel == 2:
            return f"{c[0]}p{pai}{c[1]}"
        return f"{c[0]}{c[1]}p{pai}"
    if kind == "daiminkan":
        c = (consumed + [pai, pai, pai])[:3]
        if rel == 3:
            return f"m{pai}{c[0]}{c[1]}{c[2]}"
        if rel == 2:
            return f"{c[0]}m{pai}{c[1]}{c[2]}"
        return f"{c[0]}{c[1]}{c[2]}m{pai}"
    if kind == "ankan":
        c = (consumed + [pai] * 4)[:4]
        return f"{c[0]}{c[1]}{c[2]}a{c[3]}"
    if kind == "kakan":
        c = (consumed + [pai] * 4)[:4]
        return f"{c[0]}{c[1]}k{c[2]}{pai}"
    return None


def _ten_string(winner: dict) -> str:
    fans = winner.get("fans") or []
    han = len(fans)
    fu = int(winner.get("fu") or 0)
    point = int(winner.get("point") or 0)
    if fu and han:
        return f"{fu}符{han}飜{point}点"
    if point:
        return f"{point}点"
    return "和了"


def _yaku_strings(winner: dict) -> list[str]:
    out = []
    for fan in winner.get("fans") or []:
        out.append(str(fan))
    return out


def _result_array(k) -> list[Any]:
    result = k.result or {}
    delta = list(result.get("delta") or [0, 0, 0, 0])
    delta = (delta + [0, 0, 0, 0])[:4]
    if result.get("kind") == "hora":
        winners = result.get("winners") or []
        if not winners:
            return ["流局", delta]
        head = ["和了", delta]
        for w in winners:
            who = int(w.get("seat") or 0)
            frm = int(w.get("from") if w.get("from") is not None else who)
            head.append([who, frm, who, _ten_string(w)] + _yaku_strings(w))
        return head
    reason = str(result.get("reason") or "流局")
    if reason in ("九種九牌", "四風連打", "四槓散了", "四家立直", "三家和了"):
        return [reason, delta]
    return ["流局", delta]


def emit_tenhou(game: Game) -> str:
    """天凤 tenhou.net/6 牌谱 JSON（每局 17 槽数组）。"""
    log: list[list[Any]] = []
    has_aka = any(
        str(t).endswith("r")
        for k in game.kyokus
        for hand in k.tehais
        for t in hand
    ) or any(
        str(t).endswith("r") for k in game.kyokus for t in k.dora_markers
    )

    for k in game.kyokus:
        chang_index = {"E": 0, "S": 1, "W": 2}.get(k.bakaze, 0)
        round_no = chang_index * 4 + max(0, k.kyoku - 1)
        dora_ind = _nums(k.dora_markers)
        draws: list[list[Any]] = [[] for _ in range(4)]
        discards: list[list[Any]] = [[] for _ in range(4)]

        for event in k.events:
            kind = event.get("type")
            actor = int(event.get("actor", 0))
            if actor < 0 or actor > 3:
                continue
            if kind == "tsumo":
                draws[actor].append(mjai_to_tenhou(event.get("pai", "?")))
            elif kind == "dahai":
                entry: Any = 60 if event.get("tsumogiri") else mjai_to_tenhou(
                    event.get("pai", "?"))
                if event.get("riichi"):
                    entry = f"r{entry}"
                discards[actor].append(entry)
            elif kind in ("chi", "pon", "daiminkan", "ankan", "kakan"):
                code = _naru_string(event)
                if code is None:
                    continue
                if kind in ("ankan", "kakan"):
                    discards[actor].append(code)
                else:
                    draws[actor].append(code)
                    if kind == "daiminkan":
                        discards[actor].append(0)
            # reach / reach_accepted / dora / hora / ryukyoku 由其它槽位表达

        hand: list[Any] = [
            [round_no, k.honba, k.kyotaku],
            list(k.scores),
            dora_ind,
            [],  # 里宝牌指示（雀魂牌谱在 HuleInfo.li_doras，暂不展开）
            _nums(k.tehais[0]), draws[0], discards[0],
            _nums(k.tehais[1]), draws[1], discards[1],
            _nums(k.tehais[2]), draws[2], discards[2],
            _nums(k.tehais[3]), draws[3], discards[3],
            _result_array(k),
        ]
        log.append(hand)

    obj = {
        "title": ["雀魂牌谱 " + game.ref.uuid, "四人麻将"],
        "name": game.names,
        "rule": {
            "disp": "雀魂四人麻将",
            "aka": 1 if has_aka else 0,
            "aka51": 1 if has_aka else 0,
            "aka52": 1 if has_aka else 0,
            "aka53": 1 if has_aka else 0,
        },
        "log": log,
    }
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def emit_meta(game: Game, formats: list[str]) -> str:
    summary = game_summary(game)
    summary["outputs"] = [FORMAT_FILENAMES[f] for f in formats]
    summary["formats"] = [FORMAT_LABELS[f] for f in formats]
    summary["player_count"] = 4
    return json.dumps(summary, ensure_ascii=False, indent=2) + "\n"


def build_outputs(game: Game, native: dict, formats: list[str],
                  perspective: int | None = None) -> dict[str, str]:
    """返回 {文件名: 文本内容}。"""
    builders = {
        FORMAT_MJAI: lambda: emit_mjai(game, perspective),
        FORMAT_TENHOU: lambda: emit_tenhou(game),
        FORMAT_NATIVE: lambda: emit_native(native),
    }
    out: dict[str, str] = {}
    for fmt in formats:
        if fmt not in builders:
            raise ValueError(f"未知输出格式：{fmt}")
        out[FORMAT_FILENAMES[fmt]] = builders[fmt]()
    out["meta.json"] = emit_meta(game, formats)
    return out
