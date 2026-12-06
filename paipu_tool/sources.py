"""输入源：本地文件 / 粘贴文本 / 剪贴板 / 采集帧，统一产出原生牌谱 JSON。

工具只做「取数」和「转换」两件事，取数层完全离线可用：
  * 雀魂原生牌谱 JSON（GetPaipuJSON.js 导出、网页 Network 保存的文件）
  * 采集脚本回传的 ``{__mjai_capture__:1, frame:"base64"}``
  * 直接粘贴的原始 Liqi 响应帧 base64
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Callable

from . import ConvertError
from . import liqi
from .link import RecordRef

ProgressCB = Callable[[str], None]


def describe(text: str) -> str:
    """给界面显示的一行类型说明，不做解析。"""
    text = (text or "").strip()
    if not text:
        return "（空）"
    if liqi.is_capture_payload(text):
        return "浏览器采集帧"
    if liqi.is_paipu_json(text):
        return "雀魂牌谱 JSON"
    if text.startswith("{"):
        return "JSON 对象（待校验）"
    if len(text) > 40 and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=\r\n \t"
                              for c in text):
        return "Base64 响应帧"
    return "无法识别的输入"


def load_text(text: str, progress: ProgressCB | None = None) -> tuple[dict, str]:
    """把任意受支持的文本转成 (native dict, 来源说明)。"""
    raw = (text or "").strip()
    if not raw:
        raise ConvertError("输入为空；请粘贴牌谱 JSON、采集帧，或先选择本地文件")

    if raw.startswith("{"):
        if liqi.is_capture_payload(raw):
            return liqi.decode_capture(raw, progress), "浏览器采集帧"
        if liqi.is_paipu_json(raw):
            try:
                return liqi.normalize_paipu(json.loads(raw)), "雀魂牌谱 JSON"
            except ValueError as exc:
                raise ConvertError(f"牌谱 JSON 解析失败：{exc}") from exc
        # 可能是带 frame 字段但没有 marker 的采集结果
        try:
            obj = json.loads(raw)
        except ValueError as exc:
            raise ConvertError(f"JSON 解析失败：{exc}") from exc
        if isinstance(obj, dict) and isinstance(obj.get("frame"), str):
            return liqi.decode_capture(raw, progress), "响应帧 JSON"
        raise ConvertError("这个 JSON 不是雀魂牌谱（缺少 head/data.actions）")
    return liqi.decode_capture(raw, progress), "Base64 响应帧"


def load_file(path: str | Path, progress: ProgressCB | None = None) -> tuple[dict, str]:
    file_path = Path(path).expanduser()
    if not file_path.is_file():
        raise ConvertError(f"文件不存在：{file_path}")
    try:
        text = file_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ConvertError(f"读取文件失败：{exc}") from exc
    return load_text(text, progress)


def clipboard_get() -> str:
    """用 tkinter 读取系统剪贴板（GUI 模式下直接传 root 更省事）。"""
    try:
        import tkinter as tk
    except ImportError as exc:  # pragma: no cover
        raise ConvertError("当前 Python 缺少 tkinter，无法读取剪贴板") from exc
    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        root.update()
        return root.clipboard_get()
    except Exception as exc:  # noqa: BLE001
        raise ConvertError(f"读取剪贴板失败：{exc}") from exc
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:  # pragma: no cover
                pass


def ref_from_native(native: dict, fallback: RecordRef | None = None) -> RecordRef:
    """优先用链接解析结果，否则从 head.uuid 补一个。"""
    head = native.get("head") or {}
    uuid = str(head.get("uuid") or "")
    if fallback is not None and fallback.uuid:
        return fallback
    if uuid:
        return RecordRef(uuid=uuid, raw_uuid=uuid, raw=uuid)
    return RecordRef(uuid="local_paipu", raw_uuid="local_paipu", raw="")
