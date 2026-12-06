"""牌谱链接解析：UUID / 视角 / 匿名谱反编码 / 服务器识别。

链接形态（国服）::

    https://game.maj-soul.com/1/?paipu=261204-d410c4f0-51b7-48d2-865e-f99b104c1a51_a85666564
    https://game.maj-soul.com/1/?paipu=jijpmr-0415suwv-971c-67ei-ilom-qottvksmnvnn_a89702544_2

``_a<数字>`` 是主视角账号 id（只影响观看视角，不影响牌谱内容，可以省略）；
末尾 ``_2`` 表示匿名牌谱，UUID 经过字符位移编码，需要反编码才能拿到真实 ID。
参考 Fat-pig-Cui/misc-code/MatchDecode.py。
"""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass

from . import ConvertError

_ALPHABET_LEN = 36
_OFFSET = 17
_TOKEN_RE = re.compile(
    r"^(?P<uuid>[0-9a-z]{6}-[0-9a-z]{8}-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{12})"
    r"(?:_a(?P<account>\d+))?(?P<anon>_2)?$",
    re.IGNORECASE,
)
_UUID_RE = re.compile(r"^[0-9a-z]{6}-[0-9a-z-]{20,}$", re.IGNORECASE)

_SERVERS = (
    ("maj-soul.com", "cn", "国服"),
    ("mahjongsoul.com", "global", "国际服 / 日服"),
    ("yo-star.com", "global", "国际服"),
    ("majsoul", "global", "雀魂网页版"),
)


@dataclass
class RecordRef:
    """规范化后的牌谱引用。"""

    uuid: str                 # 真实（已反编码）UUID
    raw_uuid: str = ""        # 链接里原始 UUID（匿名谱时为编码态）
    account_id: str = ""      # _a 后面的视角账号 id
    anonymous: bool = False
    server: str = "cn"
    server_label: str = "国服"
    raw: str = ""             # 用户原始输入

    @property
    def share_url(self) -> str:
        base = "https://game.maj-soul.com/1/?paipu=" + self.uuid
        if self.account_id:
            base += "_a" + self.account_id
        return base

    @property
    def safe_name(self) -> str:
        """用作输出文件名（去掉任何路径分隔符）。"""
        return re.sub(r"[^0-9A-Za-z_-]", "_", self.uuid or "paipu")[:80]


def _map_char(ch: str, delta: int) -> str:
    """在 0-9a-z 的 36 进制环上移动字符；'-' 原样保留。"""
    code = ord(ch)
    if ord("0") <= code <= ord("9"):
        index = code - ord("0")
    elif ord("a") <= code <= ord("z"):
        index = code - ord("a") + 10
    else:
        return ch
    index = (index + delta + 2 * _ALPHABET_LEN) % _ALPHABET_LEN
    if index <= 9:
        return chr(index + ord("0"))
    return chr(index + ord("a") - 10)


def decode_anonymous_uuid(uuid: str) -> str:
    """匿名牌谱 UUID -> 普通 UUID（每位按 ``-(OFFSET+i)`` 循环左移）。"""
    return "".join(_map_char(ch, -(_OFFSET + i)) for i, ch in enumerate(uuid))


def encode_anonymous_uuid(uuid: str) -> str:
    """普通 UUID -> 匿名牌谱 UUID（用于测试与反向校验）。"""
    return "".join(_map_char(ch, _OFFSET + i) for i, ch in enumerate(uuid))


def _server_of(host: str) -> tuple[str, str]:
    host = (host or "").lower()
    for needle, key, label in _SERVERS:
        if needle in host:
            return key, label
    return "unknown", "未识别"


def parse_link(text: str) -> RecordRef:
    """解析完整 URL / ``paipu=`` 片段 / 裸 token / 裸 UUID。"""
    raw = (text or "").strip().strip("\"'")
    if not raw:
        raise ConvertError("请先输入雀魂牌谱链接或 UUID")

    host = ""
    token = raw
    if "://" in raw:
        parsed = urllib.parse.urlparse(raw)
        host = parsed.netloc
        query = urllib.parse.parse_qs(parsed.query)
        if "paipu" in query:
            token = query["paipu"][0]
        else:
            found = re.search(r"paipu=([^&?#\s]+)", raw)
            token = found.group(1) if found else raw
    else:
        found = re.search(r"paipu=([^&?#\s]+)", raw)
        if found:
            token = found.group(1)

    token = urllib.parse.unquote(token).strip().strip("/")
    # 有些链接把路径参数也带进来了，只取第一个 token
    token = token.split("&")[0].split("?")[0]

    match = _TOKEN_RE.match(token)
    if match:
        raw_uuid = match.group("uuid")
        account = match.group("account") or ""
        anonymous = bool(match.group("anon"))
    else:
        # 宽松兜底：只含 UUID（无 _a / _2）
        candidate = re.split(r"_", token)[0]
        if not _UUID_RE.match(candidate) or "-" not in candidate:
            raise ConvertError(f"无法从输入中识别牌谱 ID：{token[:70]}")
        raw_uuid, account, anonymous = candidate, "", False

    uuid = decode_anonymous_uuid(raw_uuid) if anonymous else raw_uuid
    server, label = _server_of(host)
    return RecordRef(
        uuid=uuid,
        raw_uuid=raw_uuid,
        account_id=account,
        anonymous=anonymous,
        server=server,
        server_label=label,
        raw=raw,
    )


def seat_from_account(ref: RecordRef, accounts: list[dict]) -> int:
    """用 ``_a`` 账号 id 在 head.accounts 里找主视角座位；找不到回退东起(0)。"""
    if not ref.account_id:
        return 0
    for account in accounts or []:
        if str(account.get("account_id", "")) == ref.account_id:
            try:
                return int(account.get("seat", 0))
            except (TypeError, ValueError):
                return 0
    return 0
