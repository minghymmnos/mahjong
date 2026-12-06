"""零依赖 protobuf 编解码器，由 vendor/liqi.json（protobuf.js 描述符）驱动。

不依赖 google.protobuf，也不需要 protoc 生成代码。协议更新时只需替换
liqi.json，转换链路其余部分不用改。

支持：
  * varint / length-delimited / fixed32 / fixed64 四种 wire type
  * repeated（含 packed 数值数组）
  * 嵌套消息、枚举（按整数返回）、未知字段跳过
  * 对称的 encode_message()，用于构造请求帧和生成测试样本
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

VARINT_TYPES = {
    "uint32", "uint64", "int32", "int64",
    "sint32", "sint64", "bool", "enum",
}
FIXED32_TYPES = {"fixed32", "sfixed32", "float"}
FIXED64_TYPES = {"fixed64", "sfixed64", "double"}
LENGTH_TYPES = {"string", "bytes"}
SCALAR_TYPES = VARINT_TYPES | FIXED32_TYPES | FIXED64_TYPES | LENGTH_TYPES


class ProtoError(ValueError):
    """协议数据损坏或描述符不匹配。"""


class Schema:
    """liqi.json 的只读索引。"""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        with self.path.open("r", encoding="utf-8") as fh:
            doc = json.load(fh)
        try:
            top: dict = doc["nested"]["lq"]["nested"]
        except (KeyError, TypeError) as exc:  # pragma: no cover
            raise ProtoError("liqi.json 不是预期的 protobuf.js 描述符") from exc
        # protobuf.js 把 message 内嵌类型放在 parent.nested 下（例如
        # RecordGame.AccountInfo）。同时用全名和短名建索引，短名不覆盖顶层。
        self.messages: dict = dict(top)
        for parent, spec in top.items():
            for child, child_spec in (spec.get("nested") or {}).items():
                self.messages.setdefault(f"{parent}.{child}", child_spec)
                self.messages.setdefault(child, child_spec)
        self._by_id: dict[str, dict[int, tuple[str, dict]]] = {}
        self._by_name: dict[str, dict[str, dict]] = {}
        for msg_name, spec in self.messages.items():
            fields = spec.get("fields") or {}
            self._by_name[msg_name] = fields
            self._by_id[msg_name] = {
                int(f["id"]): (fname, f) for fname, f in fields.items()
            }

    def fields(self, msg: str) -> dict[str, dict]:
        return self._by_name.get(_short(msg), {})

    def field(self, msg: str, fid: int) -> tuple[str, dict] | None:
        return self._by_id.get(_short(msg), {}).get(fid)

    def has_message(self, type_name: str) -> bool:
        return _short(type_name) in self.messages

    def nested(self, parent: str, type_name: str) -> str | None:
        """解析 protobuf.js 里可能出现的内嵌类型引用 A.B。"""
        leaf = type_name.rsplit(".", 1)[-1]
        owner = _short(parent)
        full = f"{owner}.{leaf}"
        if full in self.messages:
            return full
        if type_name in self.messages:
            return type_name
        if leaf in self.messages:
            return leaf
        parent_spec = self.messages.get(owner) or {}
        if leaf in (parent_spec.get("nested") or {}):
            return full
        return None


def _short(name: str) -> str:
    return str(name).rsplit(".", 1)[-1]


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    value = 0
    shift = 0
    while pos < len(buf):
        byte = buf[pos]
        pos += 1
        value |= (byte & 0x7F) << shift
        if byte < 0x80:
            return value, pos
        shift += 7
        if shift > 70:  # pragma: no cover
            raise ProtoError("varint 过长")
    raise ProtoError("varint 截断")


def write_varint(value: int) -> bytes:
    value &= (1 << 64) - 1
    out = bytearray()
    while True:
        byte = value & 0x7F
        value >>= 7
        if value:
            out.append(byte | 0x80)
        else:
            out.append(byte)
            return bytes(out)


def _cast_numeric(type_name: str, value: int):
    if type_name == "bool":
        return bool(value)
    if type_name in ("int32", "sfixed32"):
        value &= 0xFFFFFFFF
        return value - (1 << 32) if value >= (1 << 31) else value
    if type_name in ("int64", "sfixed64"):
        value &= (1 << 64) - 1
        return value - (1 << 64) if value >= (1 << 63) else value
    if type_name in ("sint32", "sint64"):  # pragma: no cover - zigzag
        return (value >> 1) ^ -(value & 1)
    if type_name in ("uint32", "fixed32"):
        return value & 0xFFFFFFFF
    return value


def _skip(buf: bytes, pos: int, wire: int) -> int:
    if wire == 0:
        _, pos = read_varint(buf, pos)
        return pos
    if wire == 1:
        return pos + 8
    if wire == 2:
        length, pos = read_varint(buf, pos)
        return pos + length
    if wire == 5:
        return pos + 4
    raise ProtoError(f"不支持的 wire type {wire}")


def _decode_value(schema: Schema, owner: str, type_name: str,
                  wire: int, buf: bytes, pos: int):
    """返回 (值, 新的 pos)。"""
    if type_name in LENGTH_TYPES or not (
        type_name in SCALAR_TYPES or _looks_enum(schema, owner, type_name)
    ):
        # string / bytes / 嵌套消息
        if wire != 2:
            return None, _skip(buf, pos, wire)
        length, pos = read_varint(buf, pos)
        raw = bytes(buf[pos:pos + length])
        pos += length
        if type_name == "string":
            return raw.decode("utf-8", errors="replace"), pos
        if type_name == "bytes":
            return raw, pos
        target = schema.nested(owner, type_name)
        if target is None:
            return raw, pos  # 未知消息：保留原始字节
        return decode_message(schema, target, raw), pos

    if type_name in VARINT_TYPES or _looks_enum(schema, owner, type_name):
        if wire == 0:
            value, pos = read_varint(buf, pos)
            return _cast_numeric(type_name, value), pos
        if wire == 2:
            # packed repeated，由调用方处理；这里退化为跳过
            return None, _skip(buf, pos, wire)
        return None, _skip(buf, pos, wire)
    if type_name in FIXED32_TYPES:
        if wire != 5:
            return None, _skip(buf, pos, wire)
        raw = buf[pos:pos + 4]
        pos += 4
        if type_name == "float":
            return struct.unpack("<f", raw)[0], pos
        return struct.unpack("<I", raw)[0], pos
    if type_name in FIXED64_TYPES:
        if wire != 1:
            return None, _skip(buf, pos, wire)
        raw = buf[pos:pos + 8]
        pos += 8
        if type_name == "double":
            return struct.unpack("<d", raw)[0], pos
        return struct.unpack("<Q", raw)[0], pos
    return None, _skip(buf, pos, wire)


def _looks_enum(schema: Schema, owner: str, type_name: str) -> bool:
    spec = schema.messages.get(_short(type_name)) or {}
    return "values" in spec


def decode_message(schema: Schema, msg: str, blob: bytes) -> dict:
    """把一个 protobuf 消息解码成普通 dict（字段名保持 snake_case）。"""
    blob = bytes(blob or b"")
    name = _short(msg)
    if name not in schema.messages:
        raise ProtoError(f"描述符中不存在消息 {msg}")
    out: dict = {}
    pos = 0
    total = len(blob)
    while pos < total:
        tag, pos = read_varint(blob, pos)
        fid, wire = tag >> 3, tag & 7
        if fid == 0:
            raise ProtoError("非法字段号 0")
        info = schema.field(name, fid)
        if info is None:
            pos = _skip(blob, pos, wire)
            continue
        fname, fspec = info
        type_name = fspec["type"]
        repeated = fspec.get("rule") == "repeated"

        # packed 数值数组
        if wire == 2 and repeated and (
            type_name in VARINT_TYPES or type_name in FIXED32_TYPES
            or type_name in FIXED64_TYPES or _looks_enum(schema, name, type_name)
        ) and type_name not in LENGTH_TYPES:
            length, pos = read_varint(blob, pos)
            chunk = blob[pos:pos + length]
            pos += length
            q = 0
            while q < len(chunk):
                if type_name in FIXED32_TYPES or type_name in FIXED64_TYPES:
                    step = 4 if type_name in FIXED32_TYPES else 8
                    raw = chunk[q:q + step]
                    q += step
                    fmt = "<f" if type_name == "float" else "<d" if type_name == "double" else (
                        "<I" if step == 4 else "<Q"
                    )
                    out.setdefault(fname, []).append(struct.unpack(fmt, raw)[0])
                else:
                    value, q = read_varint(chunk, q)
                    out.setdefault(fname, []).append(_cast_numeric(type_name, value))
            continue

        value, pos = _decode_value(schema, name, type_name, wire, blob, pos)
        if value is None:
            continue
        if repeated:
            out.setdefault(fname, []).append(value)
        else:
            out[fname] = value
    return out


# ---------------------------------------------------------------------------
# 编码（用于生成 fetchGameRecord 请求帧与构造测试样本）
# ---------------------------------------------------------------------------

def _encode_varint_value(type_name: str, value) -> bytes:
    if type_name == "bool":
        return write_varint(1 if value else 0)
    number = int(value)
    if type_name in ("sint32", "sint64"):  # pragma: no cover
        number = (number << 1) ^ (number >> 63)
    return write_varint(number & ((1 << 64) - 1))


def _encode_value(schema: Schema, owner: str, type_name: str, value) -> bytes:
    if type_name == "string":
        raw = str(value).encode("utf-8")
    elif type_name == "bytes":
        raw = value if isinstance(value, (bytes, bytearray)) else str(value).encode("utf-8")
    elif type_name not in SCALAR_TYPES and not _looks_enum(schema, owner, type_name):
        target = schema.nested(owner, type_name)
        if target is None:
            raise ProtoError(f"无法编码未知消息类型 {type_name}")
        if isinstance(value, (bytes, bytearray)):
            raw = bytes(value)
        else:
            raw = encode_message(schema, target, value or {})
    elif type_name in FIXED32_TYPES:
        fmt = "<f" if type_name == "float" else "<I"
        return struct.pack(fmt, float(value) if type_name == "float" else int(value))
    elif type_name in FIXED64_TYPES:
        fmt = "<d" if type_name == "double" else "<Q"
        return struct.pack(fmt, float(value) if type_name == "double" else int(value))
    else:
        return _encode_varint_value(type_name, value)
    return write_varint(len(raw)) + raw


def encode_message(schema: Schema, msg: str, obj: dict) -> bytes:
    """把 dict 编码成 protobuf 消息（repeated 用非 packed 写法，兼容 protobuf.js）。"""
    name = _short(msg)
    fields = schema.fields(name)
    out = bytearray()
    for fname, value in (obj or {}).items():
        fspec = fields.get(fname)
        if fspec is None:
            raise ProtoError(f"{name} 中不存在字段 {fname}")
        fid = int(fspec["id"])
        type_name = fspec["type"]
        repeated = fspec.get("rule") == "repeated"
        items = list(value) if repeated else [value]
        for item in items:
            wire = 2 if (
                type_name in LENGTH_TYPES
                or (type_name not in SCALAR_TYPES and not _looks_enum(schema, name, type_name))
            ) else 1 if type_name in FIXED64_TYPES else 5 if type_name in FIXED32_TYPES else 0
            out += write_varint((fid << 3) | wire)
            out += _encode_value(schema, name, type_name, item)
    return bytes(out)
