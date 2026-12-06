"""转换编排：输入 -> IR -> 三种输出 -> 校验 -> 落盘。"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from . import ConvertError
from .emitters import ALL_FORMATS, build_outputs
from .ir import Game, build_game, game_summary
from .link import RecordRef, parse_link, seat_from_account
from .sources import ref_from_native
from .validate import validate_game, validate_outputs

ProgressCB = Callable[[str], None]


@dataclass
class ConvertResult:
    game: Game
    native: dict
    outputs: dict[str, str]
    out_dir: Path
    written: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def summary_text(self) -> str:
        s = game_summary(self.game)
        lines = [
            f"牌谱：{s['uuid']}  ({s['server']})",
            f"玩家：{' / '.join(s['players'])}",
            f"局数：{s['kyoku_count']}    事件数：{s['event_count']}    协议版本：{s['version']}",
            f"最终点数：{', '.join(str(x) for x in s['final_scores'])}",
            f"输出：{', '.join(self.outputs.keys())}",
        ]
        if self.warnings:
            lines.append("提示：" + "；".join(self.warnings[:4]))
        if self.errors:
            lines.append("校验问题：" + "；".join(self.errors[:4]))
        return "\n".join(lines)


def _report(progress: ProgressCB | None, text: str) -> None:
    if progress:
        progress(text)


def prepare(native: dict,
            link_text: str = "",
            perspective: int | None = None,
            progress: ProgressCB | None = None) -> tuple[Game, dict, RecordRef, int | None]:
    """完成解析与归一化，但不写文件。"""
    _report(progress, "正在解析牌谱链接…")
    ref: RecordRef | None = None
    if (link_text or "").strip():
        try:
            ref = parse_link(link_text)
        except ConvertError:
            # 允许用户在输入框里直接粘 JSON / base64；链接解析失败不算错误
            ref = None
    ref = ref_from_native(native, ref)

    _report(progress, "正在归一化四人麻将事件流…")
    game = build_game(native, ref)

    if perspective is None or perspective == -1:
        # 自动视角：用链接里的 _a 账号 id 匹配 head.accounts
        seat = seat_from_account(ref, game.accounts)
        effective = None  # 全知输出；视角仅记在 meta 里
    else:
        seat = perspective
        effective = perspective
    game.view_seat = seat
    _report(progress, f"已解析 {len(game.kyokus)} 局 / {game.event_count} 个事件")
    return game, native, ref, effective


def convert(native: dict,
            formats: list[str],
            out_dir: str | Path,
            link_text: str = "",
            perspective: int | None = None,
            name_hint: str = "",
            progress: ProgressCB | None = None,
            write: bool = True) -> ConvertResult:
    """主入口。formats 是 ALL_FORMATS 的子集。"""
    if not formats:
        raise ConvertError("请至少勾选一种转换格式")
    unknown = [f for f in formats if f not in ALL_FORMATS]
    if unknown:
        raise ConvertError(f"未知的输出格式：{unknown}")

    game, norm, ref, effective = prepare(native, link_text, perspective, progress)

    _report(progress, "正在生成输出…")
    outputs = build_outputs(game, norm, formats, effective)

    _report(progress, "正在校验输出…")
    err1, warn1 = validate_game(game)
    err2, warn2 = validate_outputs(outputs, game)
    errors = err1 + err2
    warnings = warn1 + warn2

    target = Path(out_dir).expanduser()
    folder_name = (name_hint or ref.safe_name or "paipu").strip()
    folder_name = "".join(c for c in folder_name if c not in '\\/:*?"<>|')[:80]
    target = target / (folder_name or "paipu")

    result = ConvertResult(
        game=game, native=norm, outputs=outputs, out_dir=target,
        errors=errors, warnings=warnings,
    )
    if write:
        target.mkdir(parents=True, exist_ok=True)
        for filename, content in outputs.items():
            path = target / filename
            path.write_text(content, encoding="utf-8")
            result.written.append(path)
        _report(progress, f"已写入 {len(result.written)} 个文件：{target}")
    return result
