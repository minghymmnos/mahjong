"""Liqi 协议层：Wrapper / 帧 / ResGameRecord / GameDetailRecords 解码。

输入可以是：
  * 已导出的雀魂原生牌谱 JSON（GetPaipuJSON.js 风格）
  * 浏览器采集脚本回传的 base64 响应帧
  * 直接粘贴的原始响应帧 base64

统一产出 ``{"head": {...}, "data": {"name": ..., "data": {"version", "actions" | "records"}}}``，
即后续 IR / emitter 唯一认识的原生结构。全部由标准库完成。
"""

from __future__ import annotations

import base64
import gzip
import json
import urllib.request
from pathlib import Path
from typing import Callable

from . import ConvertError
from .pb import ProtoError, Schema, decode_message, encode_message

DEFAULT_WEB_VERSION = "0.11.252.w"
CAPTURE_MARKER = "__mjai_capture__"
CAPTURE_MSG_ID = 0xF1A1

_VENDOR = Path(__file__).resolve().parent.parent / "vendor"
_SCHEMA: Schema | None = None
ProgressCB = Callable[[str], None]


def schema() -> Schema:
    global _SCHEMA
    if _SCHEMA is None:
        path = _VENDOR / "liqi.json"
        if not path.is_file():
            raise ConvertError(f"缺少协议描述符：{path}")
        _SCHEMA = Schema(path)
    return _SCHEMA


# ---------------------------------------------------------------------------
# Wrapper 与帧
# ---------------------------------------------------------------------------

def wrap(name: str, data: bytes) -> bytes:
    return encode_message(schema(), "Wrapper", {"name": name, "data": bytes(data)})


def unwrap(blob: bytes) -> tuple[str, bytes]:
    obj = decode_message(schema(), "Wrapper", blob)
    return str(obj.get("name") or ""), bytes(obj.get("data") or b"")


def decode_named(blob: bytes) -> dict:
    """把 ``Wrapper{name,data}`` 解成 ``{"name": ..., "data": {...}}``。"""
    name, inner = unwrap(blob)
    short = name.rsplit(".", 1)[-1]
    data: dict = {}
    s = schema()
    if short and s.has_message(short):
        try:
            data = decode_message(s, short, inner)
        except ProtoError:
            data = {}
    return {"name": name, "data": data}


def parse_frame(frame: bytes) -> dict:
    """解析 ``0x02/0x03 | uint16_le msg_id | Wrapper``。"""
    frame = bytes(frame or b"")
    if len(frame) < 4 or frame[0] not in (2, 3):
        raise ConvertError("不是有效的 Liqi 请求/响应帧")
    msg_id = int.from_bytes(frame[1:3], "little")
    try:
        name, data = unwrap(frame[3:])
    except ProtoError as exc:
        raise ConvertError(f"帧内 Wrapper 解码失败：{exc}") from exc
    return {"kind": "request" if frame[0] == 2 else "response",
            "msg_id": msg_id, "name": name, "payload": data}


def build_fetch_frame(game_uuid: str,
                      version: str = DEFAULT_WEB_VERSION,
                      msg_id: int = CAPTURE_MSG_ID) -> bytes:
    """构造 ``.lq.Lobby.fetchGameRecord`` 请求帧，供浏览器采集脚本使用。"""
    req = encode_message(schema(), "ReqGameRecord", {
        "game_uuid": game_uuid,
        "client_version_string": "web-" + (version or DEFAULT_WEB_VERSION).replace(".w", ""),
    })
    return b"\x02" + msg_id.to_bytes(2, "little") + wrap(
        ".lq.Lobby.fetchGameRecord", req
    )


# ---------------------------------------------------------------------------
# GameDetailRecords
# ---------------------------------------------------------------------------

def _maybe_gunzip(blob: bytes) -> bytes:
    if blob[:2] == b"\x1f\x8b":
        try:
            return gzip.decompress(blob)
        except OSError as exc:
            raise ConvertError(f"牌谱 gzip 解压失败：{exc}") from exc
    return blob


def decode_game_detail(blob: bytes) -> dict:
    """``ResGameRecord.data`` -> ``{"name", "data": {"version", "actions"/"records"}}``。"""
    blob = _maybe_gunzip(bytes(blob or b""))
    if not blob:
        raise ConvertError("牌谱数据为空")
    s = schema()

    outer_name, inner = "", b""
    try:
        outer_name, inner = unwrap(blob)
    except ProtoError:
        inner = blob

    detail: dict = {}
    candidates = [inner] if inner else []
    candidates.append(blob)
    for candidate in candidates:
        try:
            trial = decode_message(s, "GameDetailRecords", candidate)
        except ProtoError:
            continue
        if trial.get("version") or trial.get("actions") or trial.get("records"):
            detail = trial
            break
    if not detail:
        raise ConvertError("无法解码 GameDetailRecords（协议可能已更新）")

    actions: list[dict] = []
    for action in detail.get("actions") or []:
        item = dict(action)
        result = item.get("result")
        if isinstance(result, (bytes, bytearray)) and result:
            try:
                item["result"] = decode_named(bytes(result))
            except ProtoError:
                item.pop("result", None)
        actions.append(item)

    records = []
    for record in detail.get("records") or []:
        if isinstance(record, (bytes, bytearray)) and record:
            try:
                records.append(decode_named(bytes(record)))
            except ProtoError:
                continue

    out = {
        "version": int(detail.get("version") or 0),
        "actions": actions,
        "records": records,
    }
    # 保留其余字段（bar 等），但 bytes 转 base64 以便 JSON 序列化
    for key, value in detail.items():
        if key in ("version", "actions", "records"):
            continue
        out[key] = _jsonable(value)
    return {"name": outer_name or ".lq.GameDetailRecords", "data": out}


def _jsonable(value):
    if isinstance(value, (bytes, bytearray)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(v) for v in value]
    return value


def _http_get(url: str, timeout: float = 30) -> bytes:
    request = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0", "Accept": "*/*"}
    )
    for handler in (urllib.request.ProxyHandler(), urllib.request.ProxyHandler({})):
        try:
            opener = urllib.request.build_opener(handler)
            with opener.open(request, timeout=timeout) as response:
                return response.read()
        except Exception:  # noqa: BLE001 - 试完两种代理方式再报错
            continue
    raise ConvertError(f"下载牌谱数据文件失败：{url}")


def decode_res_game_record(payload: bytes,
                           progress: ProgressCB | None = None) -> dict:
    """``ResGameRecord`` 消息体 -> 原生牌谱 JSON dict。"""
    s = schema()
    try:
        response = decode_message(s, "ResGameRecord", payload)
    except ProtoError as exc:
        raise ConvertError(f"ResGameRecord 解码失败：{exc}") from exc

    error = response.get("error") or {}
    code = int(error.get("code") or 0) if isinstance(error, dict) else 0
    if code:
        hint = ""
        if code == 151:
            hint = "（151：服务器拒绝了非官方客户端构造的请求，请让已登录网页自己发起牌谱请求）"
        elif code == 1004:
            hint = "（1004：需要登录态，请确认网页已登录雀魂账号）"
        raise ConvertError(f"网页返回错误码 {code}{hint}")

    blob = bytes(response.get("data") or b"")
    if not blob and response.get("data_url"):
        if progress:
            progress("正在下载牌谱数据文件…")
        blob = _http_get(str(response["data_url"]))
    if not blob:
        raise ConvertError("牌谱数据为空（可能已被官方清理）")

    if progress:
        progress("正在解码牌谱…")
    head = _jsonable(response.get("head") or {})
    if not isinstance(head, dict):
        head = {}
    return {"head": head, "data": decode_game_detail(blob)}


# ---------------------------------------------------------------------------
# 输入判定
# ---------------------------------------------------------------------------

def is_capture_payload(text: str) -> bool:
    text = (text or "").strip()
    if not text.startswith("{"):
        return False
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return False
    return (
        isinstance(obj, dict)
        and obj.get(CAPTURE_MARKER) == 1
        and isinstance(obj.get("frame"), str)
        and bool(obj["frame"])
    )


def is_paipu_json(text: str) -> bool:
    text = (text or "").strip()
    if not text.startswith("{"):
        return False
    try:
        obj = json.loads(text)
    except (ValueError, TypeError):
        return False
    return _find_container(obj)[1] is not None


def _find_container(obj) -> tuple[dict, dict | None]:
    """在多种原生牌谱布局里找到 (head, 含 actions/records 的容器)。"""
    if isinstance(obj, list):
        return {}, {"actions": obj}
    if not isinstance(obj, dict):
        return {}, None
    head = obj.get("head") if isinstance(obj.get("head"), dict) else {}
    data = obj.get("data")
    if isinstance(data, dict):
        inner = data.get("data")
        if isinstance(inner, dict) and ("actions" in inner or "records" in inner):
            return head, inner
        if "actions" in data or "records" in data:
            return head, data
    if "actions" in obj or "records" in obj:
        return head, obj
    return head, None


def normalize_paipu(obj) -> dict:
    """把任意可识别的牌谱 JSON 规整成统一原生结构。"""
    head, container = _find_container(obj)
    if container is None:
        raise ConvertError("这不是雀魂牌谱 JSON（缺少 actions / records）")
    actions = container.get("actions") or []
    records = container.get("records") or []
    if not isinstance(actions, list):
        actions = []
    if not isinstance(records, list):
        records = []
    if not actions and not records:
        raise ConvertError("牌谱中没有任何动作记录")
    inner = {k: v for k, v in container.items() if k not in ("actions", "records")}
    inner["version"] = int(container.get("version") or 0)
    inner["actions"] = actions
    inner["records"] = records
    name = ""
    if isinstance(obj, dict) and isinstance(obj.get("data"), dict):
        name = str(obj["data"].get("name") or "")
    return {
        "head": head,
        "data": {"name": name or ".lq.GameDetailRecords", "data": inner},
    }


def decode_capture(text: str, progress: ProgressCB | None = None) -> dict:
    """把采集脚本回传的 JSON（或纯 base64 帧）解成原生牌谱 JSON。"""
    text = (text or "").strip()
    encoded = ""
    if text.startswith("{"):
        try:
            obj = json.loads(text)
        except ValueError as exc:
            raise ConvertError(f"采集数据不是合法 JSON：{exc}") from exc
        if not isinstance(obj, dict):
            raise ConvertError("采集数据格式不正确")
        if obj.get(CAPTURE_MARKER) == 1:
            encoded = str(obj.get("frame") or "")
        elif isinstance(obj.get("frame"), str):
            encoded = obj["frame"]
        else:
            # 也可能直接粘的就是牌谱 JSON
            return normalize_paipu(obj)
    else:
        encoded = text
    if not encoded:
        raise ConvertError("采集数据里没有帧内容")
    try:
        frame = base64.b64decode(encoded, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"采集帧不是有效 base64：{exc}") from exc
    parsed = parse_frame(frame)
    return decode_res_game_record(parsed["payload"], progress)


def native_from_blob(blob: bytes, progress: ProgressCB | None = None) -> dict:
    """直接把 ``ResGameRecord.data`` blob（或已包装帧）转成原生牌谱 JSON。"""
    try:
        return {"head": {}, "data": decode_game_detail(blob)}
    except ConvertError:
        parsed = parse_frame(blob)
        return decode_res_game_record(parsed["payload"], progress)
