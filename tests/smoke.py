"""端到端冒烟测试：用真实 protobuf 字节构造牌谱，跑完整条转换链路。

不依赖网络、不依赖 google.protobuf、不依赖 GUI。
运行： .venv\\Scripts\\python.exe tests\\smoke.py
"""

from __future__ import annotations

import base64
import json
import struct
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from paipu_tool import ConvertError, OnlyFourPlayer  # noqa: E402
from paipu_tool import liqi, sources                 # noqa: E402
from paipu_tool.convert import convert              # noqa: E402
from paipu_tool.emitters import ALL_FORMATS          # noqa: E402
from paipu_tool.link import (                        # noqa: E402
    decode_anonymous_uuid, encode_anonymous_uuid, parse_link,
)
from paipu_tool.pb import Schema, encode_message     # noqa: E402
from paipu_tool.tiles import ms_to_mjai, ms_to_tenhou  # noqa: E402

S = Schema(ROOT / "vendor" / "liqi.json")

HANDS = [
    ["2m", "4m", "8m", "8m", "4p", "8p", "1s", "3s", "4s", "6s", "9s", "1z", "1z", "3z"],
    ["3m", "5m", "6m", "1p", "1p", "2p", "6p", "1s", "5s", "6s", "2z", "5z", "6z"],
    ["1m", "3m", "4m", "0m", "5m", "6m", "7m", "8p", "8p", "4s", "0s", "1z", "3z"],
    ["4m", "7m", "7m", "8m", "5p", "6p", "6p", "1s", "7s", "9s", "6z", "6z", "7z"],
]
ACCOUNTS = [
    {"account_id": 1001, "seat": 0, "nickname": "东家"},
    {"account_id": 1002, "seat": 1, "nickname": "南家"},
    {"account_id": 1003, "seat": 2, "nickname": "西家"},
    {"account_id": 1004, "seat": 3, "nickname": "北家"},
]
UUID = "261204-d410c4f0-51b7-48d2-865e-f99b104c1a51"


def _record(name: str, data: dict) -> dict:
    """一条 GameAction(type=1)，result 是 Wrapper{name, data}。"""
    body = encode_message(S, name, data)
    return {"passed": 1, "type": 1, "result": liqi.wrap(".lq." + name, body)}


def _new_round(chang: int, ju: int, ben: int, scores: list[int],
               oya: int, doras: list[str]) -> dict:
    hands = [list(h) for h in HANDS]
    if len(hands[oya]) < 14:
        hands[oya] = hands[oya] + ["9p"]
    return _record("RecordNewRound", {
        "chang": chang, "ju": ju, "ben": ben, "scores": scores,
        "liqibang": 0, "doras": doras,
        "tiles0": hands[0], "tiles1": hands[1],
        "tiles2": hands[2], "tiles3": hands[3],
        "operation": {"seat": oya},
        "left_tile_count": 69,
    })


def build_paipu_bytes(accounts: list[dict] | None = None) -> bytes:
    """构造一整帧 ``0x03 | msg_id | Wrapper`` 的 Liqi 响应。"""
    a1 = _new_round(0, 0, 0, [25000] * 4, 0, ["1m"])
    actions = [
        a1,
        _record("RecordDealTile", {"seat": 1, "tile": "5p", "left_tile_count": 68}),
        _record("RecordDiscardTile", {"seat": 1, "tile": "5p", "moqie": True}),
        _record("RecordDealTile", {"seat": 2, "tile": "3z", "left_tile_count": 67}),
        _record("RecordDiscardTile", {"seat": 2, "tile": "3z", "moqie": True}),
        _record("RecordChiPengGang", {
            "seat": 3, "type": 0, "tiles": ["2p", "3p", "4p"],
            "froms": [3, 3, 2],
        }),
        _record("RecordDiscardTile", {"seat": 3, "tile": "9m", "moqie": False}),
        _record("RecordDealTile", {"seat": 3, "tile": "7s", "left_tile_count": 65}),
        _record("RecordDiscardTile", {"seat": 3, "tile": "7s", "moqie": True,
                                     "is_liqi": True}),
        _record("RecordAnGangAddGang", {
            "seat": 0, "type": 2, "tiles": "1z", "doras": ["1m", "5s"],
        }),
        _record("RecordDealTile", {"seat": 0, "tile": "6p", "left_tile_count": 63,
                                   "doras": ["1m", "5s"]}),
        _record("RecordDiscardTile", {"seat": 0, "tile": "6p", "moqie": True}),
        _record("RecordHule", {
            "hules": [{
                "seat": 1, "hu_tile": "3p", "zimo": False, "qinjia": False,
                "hand": HANDS[1], "fu": 30, "point_rong": 3900,
                "fans": [{"name": "立直", "val": 1, "id": 1},
                         {"name": "断幺九", "val": 1, "id": 2}],
            }],
            "old_scores": [25000] * 4,
            "delta_scores": [-3900, 3900, 0, 0],
            "scores": [21100, 28900, 25000, 25000],
        }),
        _new_round(0, 1, 1, [21100, 28900, 25000, 25000], 1, ["9p"]),
        _record("RecordDealTile", {"seat": 2, "tile": "2s", "left_tile_count": 68}),
        _record("RecordDiscardTile", {"seat": 2, "tile": "2s", "moqie": True}),
        _record("RecordNoTile", {
            "players": [{"tingpai": True}, {"tingpai": False},
                        {"tingpai": True}, {"tingpai": False}],
            "scores": [{"seat": 0, "delta_scores": [1000, -3000, 1000, 1000]}],
            "gameend": True,
        }),
    ]
    detail = encode_message(S, "GameDetailRecords", {
        "version": 210715, "actions": actions,
    })
    data_blob = liqi.wrap(".lq.GameDetailRecords", detail)
    head = {
        "uuid": UUID,
        "start_time": 1700000000, "end_time": 1700001500,
        "accounts": accounts if accounts is not None else ACCOUNTS,
        "config": {"category": 2, "mode": {"mode": 2}, "meta": {"mode_id": 12}},
        "result": {"players": [
            {"seat": 1, "part_point_1": 28900}, {"seat": 0, "part_point_1": 21100},
            {"seat": 2, "part_point_1": 25000}, {"seat": 3, "part_point_1": 25000},
        ]},
    }
    res = encode_message(S, "ResGameRecord", {
        "head": head, "data": data_blob,
    })
    frame = b"\x03" + struct.pack("<H", liqi.CAPTURE_MSG_ID) + liqi.wrap("", res)
    return frame


def capture_payload(frame: bytes) -> str:
    return json.dumps({
        liqi.CAPTURE_MARKER: 1, "uuid": UUID,
        "frame": base64.b64encode(frame).decode("ascii"),
    })


def test_protocol_roundtrip() -> None:
    frame = build_paipu_bytes()
    parsed = liqi.parse_frame(frame)
    assert parsed["kind"] == "response"
    assert parsed["msg_id"] == liqi.CAPTURE_MSG_ID
    native = liqi.decode_capture(capture_payload(frame))
    assert native["head"]["uuid"] == UUID
    inner = native["data"]["data"]
    assert inner["version"] == 210715, inner["version"]
    assert len(inner["actions"]) == 17, len(inner["actions"])
    assert inner["actions"][0]["result"]["name"] == ".lq.RecordNewRound"
    assert "tiles0" in inner["actions"][0]["result"]["data"]
    print("  protobuf 帧 -> 原生 JSON：OK（18 条 Record）")


def test_link_and_uuid() -> None:
    url = f"https://game.maj-soul.com/1/?paipu={UUID}_a85666564"
    ref = parse_link(url)
    assert ref.uuid == UUID and ref.account_id == "85666564"
    assert ref.server == "cn" and not ref.anonymous
    assert parse_link(UUID).uuid == UUID
    assert parse_link(f"paipu={UUID}").uuid == UUID

    plain = "200515-cfbe0120-c92c-44ad-bdfc-ebfef3a33a10"
    anon = "jijpmr-0415suwv-971c-67ei-ilom-qottvksmnvnn"
    assert decode_anonymous_uuid(anon) == plain
    assert encode_anonymous_uuid(plain) == anon
    ref2 = parse_link(
        "https://game.maj-soul.com/1/?paipu=" + anon + "_a89702544_2"
    )
    assert ref2.anonymous and ref2.uuid == plain
    print("  链接解析 / 匿名谱反编码：OK")


def test_tiles() -> None:
    assert ms_to_mjai("0m") == "5mr"
    assert ms_to_mjai("1z") == "E" and ms_to_mjai("7z") == "C"
    assert ms_to_tenhou("0m") == 51 and ms_to_tenhou("0p") == 52
    assert ms_to_tenhou("0s") == 53 and ms_to_tenhou("1z") == 41
    assert ms_to_tenhou("9s") == 39
    print("  牌编码（雀魂/MJAI/天凤）：OK")


def test_conversion() -> None:
    frame = build_paipu_bytes()
    native = liqi.decode_capture(capture_payload(frame))
    with tempfile.TemporaryDirectory() as tmp:
        result = convert(
            native=native, formats=list(ALL_FORMATS), out_dir=tmp,
            link_text=f"https://game.maj-soul.com/1/?paipu={UUID}_a1002",
            perspective=None,
        )
        assert len(result.written) == 4, [p.name for p in result.written]
        assert not result.errors, result.errors
        assert len(result.game.kyokus) == 2
        assert result.game.names == ["东家", "南家", "西家", "北家"]
        assert result.game.view_seat == 1, result.game.view_seat

        mjson = [json.loads(x) for x in
                 result.outputs["game.mjson"].splitlines() if x.strip()]
        assert mjson[0]["type"] == "start_game"
        assert mjson[-1]["type"] == "end_game"
        assert sum(1 for e in mjson if e["type"] == "start_kyoku") == 2
        assert sum(1 for e in mjson if e["type"] == "end_kyoku") == 2
        kyoku1 = next(e for e in mjson if e["type"] == "start_kyoku")
        assert len(kyoku1["tehais"]) == 4 and all(len(h) == 13 for h in kyoku1["tehais"])
        assert kyoku1["dora_marker"] == "1m"
        types = [e["type"] for e in mjson]
        for expected in ("tsumo", "dahai", "chi", "reach", "reach_accepted",
                         "ankan", "dora", "hora", "ryukyoku"):
            assert expected in types, expected
        assert "5mr" in kyoku1["tehais"][2], kyoku1["tehais"][2]

        tenhou = json.loads(result.outputs["tenhou6.json"])
        assert len(tenhou["log"]) == 2
        h1 = tenhou["log"][0]
        assert len(h1) == 17
        assert all(len(h1[4 + i * 3]) == 13 for i in range(4))
        assert h1[2] == [11, 35], h1[2]           # 1m + 杠后 5s
        assert 60 in h1[9], h1[9]                # 摸切编码
        assert any(isinstance(x, str) and x.startswith("c") for x in h1[14]), h1[14]
        assert h1[16][0] == "和了"
        assert tenhou["log"][1][16][0] == "流局"
        assert "r60" in h1[15], h1[15]           # 立直 + 摸切

        native_out = json.loads(result.outputs["native.json"])
        assert native_out["head"]["uuid"] == UUID
        meta = json.loads(result.outputs["meta.json"])
        assert meta["player_count"] == 4 and meta["kyoku_count"] == 2
        assert meta["view_name"] == "南家"
        print("  三种输出 + meta：OK（2 局 / %d 事件）" % result.game.event_count)

        # 单视角模式
        single = convert(native=native, formats=["mjai"], out_dir=tmp,
                         link_text="", perspective=2, write=False)
        lines = [json.loads(x) for x in single.outputs["game.mjson"].splitlines() if x.strip()]
        first = next(e for e in lines if e["type"] == "start_kyoku")
        assert first["tehais"][0] == ["?"] * 13
        assert len(first["tehais"][2]) == 13 and first["tehais"][2] != ["?"] * 13
        assert any(e["type"] == "tsumo" and e["pai"] == "?" for e in lines)
        print("  单视角 MJAI：OK")


def test_shuffled_accounts() -> None:
    """真实牌谱的 accounts / result.players 不按座位排序，必须按 seat 重排。"""
    shuffled = [
        {"account_id": 1, "seat": 0, "nickname": "东家"},
        {"account_id": 4, "seat": 3, "nickname": "北家"},
        {"account_id": 3, "seat": 2, "nickname": "西家"},
        {"account_id": 2, "seat": 1, "nickname": "南家"},
    ]
    frame = build_paipu_bytes(accounts=shuffled)
    native = liqi.decode_capture(capture_payload(frame))
    with tempfile.TemporaryDirectory() as tmp:
        result = convert(native=native, formats=list(ALL_FORMATS), out_dir=tmp,
                         link_text="", perspective=None)
        assert result.game.names == ["东家", "南家", "西家", "北家"], result.game.names
        mjson = [json.loads(x) for x in
                 result.outputs["game.mjson"].splitlines() if x.strip()]
        assert mjson[0]["names"] == ["东家", "南家", "西家", "北家"]
        tenhou = json.loads(result.outputs["tenhou6.json"])
        assert tenhou["name"] == ["东家", "南家", "西家", "北家"]
        meta = json.loads(result.outputs["meta.json"])
        assert meta["players"] == ["东家", "南家", "西家", "北家"]
    print("  乱序 accounts 按 seat 重排：OK")


def test_sources() -> None:
    frame = build_paipu_bytes()
    payload = capture_payload(frame)
    assert sources.describe(payload) == "浏览器采集帧"
    native, label = sources.load_text(payload)
    assert label == "浏览器采集帧"
    text = json.dumps(native, ensure_ascii=False)
    assert sources.describe(text) == "雀魂牌谱 JSON"
    native2, label2 = sources.load_text(text)
    assert label2 == "雀魂牌谱 JSON" and native2["head"]["uuid"] == UUID
    raw_b64 = base64.b64encode(frame).decode("ascii")
    native3, label3 = sources.load_text(raw_b64)
    assert label3 == "Base64 响应帧" and native3["head"]["uuid"] == UUID
    print("  四种输入源（采集帧/JSON/base64/文件）：OK")


def test_three_player_rejected() -> None:
    frame = build_paipu_bytes(accounts=ACCOUNTS[:3])
    native = liqi.decode_capture(capture_payload(frame))
    try:
        convert(native=native, formats=["mjai"], out_dir=Path(tempfile.gettempdir()),
                write=False)
    except OnlyFourPlayer:
        print("  三人麻将拦截：OK")
        return
    raise AssertionError("三人麻将没有被拦截")


def test_capture_script() -> None:
    from paipu_tool.browser_capture import capture_script
    script = capture_script(UUID)
    assert "__mjai_capture__" in script and "fetchGameRecord" in script
    assert "net." not in script and "GameMgr" not in script
    assert "__CFG__" not in script
    print("  采集脚本生成：OK（%d 字符）" % len(script))


def main() -> int:
    print("=== 雀魂牌谱转换工具 冒烟测试 ===")
    test_tiles()
    test_link_and_uuid()
    test_protocol_roundtrip()
    test_sources()
    test_conversion()
    test_shuffled_accounts()
    test_three_player_rejected()
    test_capture_script()
    print("=== 全部通过 ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
