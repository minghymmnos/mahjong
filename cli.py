"""命令行入口（可选）：批量/脚本化转换。

示例::

    python cli.py paipu.json --format mjai,tenhou6,native --out ./out
    python cli.py "https://game.maj-soul.com/1/?paipu=..._a123" ^
        --json paipu.json --format mjai
    python cli.py "<链接>" --playwright --format mjai,tenhou6
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from paipu_tool import ConvertError, OnlyFourPlayer
from paipu_tool import browser_capture as bc
from paipu_tool import sources
from paipu_tool.convert import convert
from paipu_tool.emitters import ALL_FORMATS


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="paipu-convert",
        description="雀魂牌谱 -> 通用 JSON（MJAI / 天凤 / 雀魂原生），仅四人麻将",
    )
    parser.add_argument("source", nargs="?", default="",
                        help="牌谱 JSON 文件、牌谱 JSON 文本、采集帧 base64，或牌谱链接")
    parser.add_argument("--json", dest="json_path", default="",
                        help="额外指定牌谱数据文件（source 为链接时使用）")
    parser.add_argument("--link", default="", help="牌谱链接（用于 UUID / 视角元数据）")
    parser.add_argument("--playwright", action="store_true",
                        help="用持久化浏览器会话自动采集（需安装 playwright）")
    parser.add_argument("--format", default=",".join(ALL_FORMATS),
                        help=f"逗号分隔，可选 {','.join(ALL_FORMATS)}")
    parser.add_argument("--out", default="out", help="输出目录（默认 ./out）")
    parser.add_argument("--view", default="auto",
                        help="auto=全知（默认），或 0/1/2/3 指定单视角")
    parser.add_argument("--name", default="", help="输出子目录名（默认用牌谱 UUID）")
    args = parser.parse_args(argv)

    formats = [x.strip() for x in args.format.split(",") if x.strip()]
    bad = [f for f in formats if f not in ALL_FORMATS]
    if bad:
        print(f"未知格式：{bad}", file=sys.stderr)
        return 2

    try:
        perspective = None if args.view == "auto" else int(args.view)
    except ValueError:
        print("--view 必须是 auto 或 0/1/2/3", file=sys.stderr)
        return 2

    def report(text: str) -> None:
        print("·", text)

    try:
        link_text = args.link or (args.source if "paipu=" in args.source or
                                  args.source.startswith("http") else "")
        native = None
        data_source = args.json_path or (args.source if not link_text else "")

        if args.playwright:
            uuid = ""
            try:
                from paipu_tool.link import parse_link
                uuid = parse_link(link_text or args.source).uuid
            except ConvertError:
                pass
            if not uuid:
                print("自动采集需要牌谱链接（含 paipu= 的 UUID）", file=sys.stderr)
                return 2
            ok, msg = bc.playwright_status()
            if not ok:
                print(msg, file=sys.stderr)
                return 2
            native = bc.fetch_with_playwright(
                f"https://game.maj-soul.com/1/?paipu={uuid}",
                Path("browser_profile"), 120, report,
            )
        elif data_source:
            candidate = Path(data_source)
            if candidate.is_file():
                native, label = sources.load_file(candidate, report)
            else:
                native, label = sources.load_text(data_source, report)
            print(f"输入：{label}")
        else:
            print("缺少牌谱数据：请给 JSON 文件、采集帧，或用 --playwright。",
                  file=sys.stderr)
            print("提示：牌谱链接只含对局 ID，不含牌谱数据。", file=sys.stderr)
            return 2

        result = convert(
            native=native, formats=formats, out_dir=args.out,
            link_text=link_text, perspective=perspective,
            name_hint=args.name, progress=report,
        )
    except OnlyFourPlayer as exc:
        print(f"不支持：{exc}", file=sys.stderr)
        return 3
    except ConvertError as exc:
        print(f"失败：{exc}", file=sys.stderr)
        return 1

    print()
    print(result.summary_text)
    print(f"输出目录：{result.out_dir}")
    for path in result.written:
        print(f"  · {path}")
    if result.errors:
        print(f"校验问题 {len(result.errors)} 项：")
        for e in result.errors[:8]:
            print("  !", e)
        return 1
    print("校验通过。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
