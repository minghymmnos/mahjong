"""tkinter 图形界面（仅四人麻将）。

    ┌ ① 输入 ────────────────────────────────────┐
    │ 链接/UUID、文件导入、剪贴板导入、采集辅助     │
    ├ ② 转换 ────────────────────────────────────┤
    │ 三种格式多选、主视角、输出目录                │
    ├ ③ 日志 / 结果 ─────────────────────────────┤
    └────────────────────────────────────────────┘
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, scrolledtext, ttk

from . import ConvertError, OnlyFourPlayer, __version__
from . import browser_capture as bc
from . import liqi, sources
from .convert import convert
from .emitters import ALL_FORMATS, FORMAT_LABELS
from .link import parse_link

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"
DEFAULT_OUT = ROOT / "out"
VIEW_OPTIONS = ["全知（推荐，牌谱完整可见）", "东家（单视角）", "南家（单视角）",
                "西家（单视角）", "北家（单视角）"]


def _load_config() -> dict:
    try:
        obj = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_config(cfg: dict) -> None:
    try:
        CONFIG_PATH.write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                               encoding="utf-8")
    except OSError:
        pass


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = _load_config()
        self.native: dict | None = None
        self.source_label = "尚未导入"
        self.busy = False
        self.watch_until = 0.0
        self.last_clipboard = ""

        root.title(f"雀魂牌谱 → 通用 JSON 转换工具  v{__version__}   〔仅四人麻将〕")
        root.geometry("880x760")
        root.minsize(780, 680)
        self._font = ("Microsoft YaHei", 10)
        self._font_bold = ("Microsoft YaHei", 10, "bold")
        try:
            root.option_add("*Font", self._font)
        except tk.TclError:
            pass

        self.var_link = tk.StringVar(value=self.cfg.get("last_link", ""))
        self.var_out = tk.StringVar(value=self.cfg.get("out_dir", str(DEFAULT_OUT)))
        try:
            view_index = int(self.cfg.get("view_index", 0))
        except (TypeError, ValueError):
            view_index = 0
        if not 0 <= view_index < len(VIEW_OPTIONS):
            view_index = 0
        self.var_view = tk.StringVar(value=VIEW_OPTIONS[view_index])
        self.var_status = tk.StringVar(value="① 请先导入牌谱数据（文件 / 剪贴板 / 采集帧）")
        self.format_vars = {
            fmt: tk.BooleanVar(value=bool(self.cfg.get("formats", {}).get(fmt, True)))
            for fmt in ALL_FORMATS
        }

        self._build()
        root.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------------
    # 界面构建
    # ------------------------------------------------------------------
    def _build(self) -> None:
        outer = ttk.Frame(self.root, padding=12)
        outer.pack(fill=tk.BOTH, expand=True)

        header = ttk.Frame(outer)
        header.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(header, text="雀魂牌谱 → 通用 JSON",
                  font=("Microsoft YaHei", 15, "bold")).pack(side=tk.LEFT)
        ttk.Label(header, text="  三种格式 · 纯离线转换 · 仅四人麻将",
                  foreground="#666").pack(side=tk.LEFT, pady=6)

        # ① 输入
        box1 = ttk.LabelFrame(outer, text=" ① 输入牌谱 ", padding=10)
        box1.pack(fill=tk.X, pady=(0, 10))
        row = ttk.Frame(box1)
        row.pack(fill=tk.X)
        ttk.Label(row, text="牌谱链接 / UUID", width=16).pack(side=tk.LEFT)
        ttk.Entry(row, textvariable=self.var_link).pack(side=tk.LEFT, fill=tk.X,
                                                       expand=True, padx=(0, 6))
        ttk.Button(row, text="解析链接", command=self._parse_link, width=10).pack(side=tk.LEFT)

        info = ttk.Frame(box1)
        info.pack(fill=tk.X, pady=(6, 2))
        self.lbl_link = ttk.Label(info, text="链接：未解析", foreground="#0a6")
        self.lbl_link.pack(side=tk.LEFT)

        btns = ttk.Frame(box1)
        btns.pack(fill=tk.X, pady=(6, 0))
        ttk.Button(btns, text="选择牌谱文件…", command=self._choose_file).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="从剪贴板导入", command=self._import_clipboard).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(btns, text="清空输入", command=self._clear_input).pack(side=tk.LEFT)
        self.lbl_source = ttk.Label(box1, text="当前输入：尚未导入", foreground="#333")
        self.lbl_source.pack(anchor=tk.W, pady=(8, 2))

        helper = ttk.LabelFrame(box1, text=" 可选：从已登录网页取数（国服限制第三方登录，转换本身不依赖它） ",
                                padding=8)
        helper.pack(fill=tk.X, pady=(4, 0))
        hrow = ttk.Frame(helper)
        hrow.pack(fill=tk.X)
        ttk.Button(hrow, text="复制采集脚本", command=self._copy_script).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(hrow, text="自动采集 (Playwright)", command=self._auto_capture).pack(side=tk.LEFT, padx=(0, 6))
        ttk.Button(hrow, text="粘贴位置说明", command=self._show_help).pack(side=tk.LEFT)
        ttk.Label(helper,
                  text="主流程建议直接导入已导出的雀魂牌谱 JSON；采集脚本为辅助路径。",
                  foreground="#777", wraplength=760).pack(anchor=tk.W, pady=(6, 0))

        # ② 转换
        box2 = ttk.LabelFrame(outer, text=" ② 转换选项 ", padding=10)
        box2.pack(fill=tk.X, pady=(0, 10))
        fmt_row = ttk.Frame(box2)
        fmt_row.pack(fill=tk.X)
        for fmt in ALL_FORMATS:
            ttk.Checkbutton(fmt_row, text=FORMAT_LABELS[fmt],
                            variable=self.format_vars[fmt]).pack(side=tk.LEFT, padx=(0, 18))
        opt_row = ttk.Frame(box2)
        opt_row.pack(fill=tk.X, pady=(10, 2))
        ttk.Label(opt_row, text="主视角", width=8).pack(side=tk.LEFT)
        ttk.Combobox(opt_row, textvariable=self.var_view, values=VIEW_OPTIONS,
                     state="readonly", width=28).pack(side=tk.LEFT, padx=(0, 18))
        ttk.Label(opt_row, text="输出目录").pack(side=tk.LEFT)
        ttk.Entry(opt_row, textvariable=self.var_out).pack(side=tk.LEFT, fill=tk.X,
                                                          expand=True, padx=(6, 6))
        ttk.Button(opt_row, text="浏览…", command=self._choose_out, width=8).pack(side=tk.LEFT)

        action = ttk.Frame(outer)
        action.pack(fill=tk.X, pady=(0, 8))
        self.btn_convert = ttk.Button(action, text="开始转换", command=self._on_convert)
        self.btn_convert.pack(side=tk.LEFT)
        ttk.Button(action, text="打开输出目录", command=self._open_out).pack(side=tk.LEFT, padx=8)
        ttk.Label(action, textvariable=self.var_status, foreground="#0a6").pack(side=tk.LEFT, padx=12)

        # ③ 日志
        box3 = ttk.LabelFrame(outer, text=" ③ 运行日志与结果 ", padding=8)
        box3.pack(fill=tk.BOTH, expand=True)
        self.log_text = scrolledtext.ScrolledText(box3, height=16, wrap=tk.WORD,
                                                  font=("Consolas", 9),
                                                  background="#fbfbfb")
        self.log_text.pack(fill=tk.BOTH, expand=True)
        self.log_text.configure(state=tk.DISABLED)
        self._log("就绪。支持三种输出：MJAI / 天凤 tenhou.net/6 / 雀魂原生 JSON。")
        self._log("提示：牌谱链接只含对局 ID，数据需从已登录网页或本地导出文件获得；本工具不模拟登录。")

    # ------------------------------------------------------------------
    # 工具方法
    # ------------------------------------------------------------------
    def _log(self, text: str) -> None:
        self.log_text.configure(state=tk.NORMAL)
        stamp = time.strftime("%H:%M:%S")
        self.log_text.insert(tk.END, f"[{stamp}] {text}\n")
        self.log_text.see(tk.END)
        self.log_text.configure(state=tk.DISABLED)

    def report(self, text: str) -> None:
        """线程安全的日志回调。"""
        self.root.after(0, self._log, text)

    def _set_status(self, text: str) -> None:
        self.var_status.set(text)

    def _thread(self, target, *args) -> None:
        if self.busy:
            messagebox.showinfo("正在处理", "已有一个任务在运行，请稍候。")
            return
        self.busy = True
        self.btn_convert.configure(state=tk.DISABLED)

        def runner():
            try:
                target(*args)
            except OnlyFourPlayer as exc:
                self.root.after(0, lambda: messagebox.showwarning("不支持三人麻将", str(exc)))
                self.report(f"✗ {exc}")
            except ConvertError as exc:
                self.root.after(0, lambda: messagebox.showerror("转换失败", str(exc)))
                self.report(f"✗ {exc}")
            except Exception as exc:  # noqa: BLE001
                self.report(f"✗ 未预期错误：{type(exc).__name__}: {exc}")
                self.root.after(0, lambda: messagebox.showerror(
                    "错误", f"{type(exc).__name__}: {exc}"))
            finally:
                self.busy = False
                self.root.after(0, lambda: self.btn_convert.configure(state=tk.NORMAL))

        threading.Thread(target=runner, daemon=True).start()

    def _clipboard(self) -> str:
        try:
            return self.root.clipboard_get()
        except tk.TclError:
            return ""

    def _set_clipboard(self, text: str) -> None:
        self.root.clipboard_clear()
        self.root.clipboard_append(text)
        self.root.update()

    # ------------------------------------------------------------------
    # 输入
    # ------------------------------------------------------------------
    def _parse_link(self) -> None:
        text = self.var_link.get().strip()
        if not text:
            messagebox.showinfo("提示", "请先粘贴牌谱链接或 UUID。")
            return
        try:
            ref = parse_link(text)
        except ConvertError as exc:
            self.lbl_link.configure(text=f"链接：{exc}", foreground="#c30")
            return
        desc = f"链接：{ref.server_label} · {ref.uuid}"
        if ref.anonymous:
            desc += " · 匿名谱（已反编码）"
        if ref.account_id:
            desc += f" · 视角账号 {ref.account_id}"
        self.lbl_link.configure(text=desc, foreground="#0a6")
        self._log(desc)

    def _store(self, native: dict, label: str) -> None:
        self.native = native
        self.source_label = label
        head = native.get("head") or {}
        uuid = str(head.get("uuid") or "")
        container = (native.get("data") or {}).get("data") or {}
        n = len(container.get("actions") or container.get("records") or [])
        text = f"当前输入：{label} · {n} 条动作" + (f" · UUID {uuid}" if uuid else "")
        self.lbl_source.configure(text=text)
        self._log(f"✓ 已导入 {label}：{n} 条动作" + (f"，UUID {uuid}" if uuid else ""))
        if uuid and not self.var_link.get().strip():
            self.var_link.set(uuid)
            self._parse_link()
        self._set_status("② 数据已就绪，请勾选格式并点「开始转换」")

    def _import_text(self, text: str, origin: str) -> None:
        if not text.strip():
            messagebox.showinfo("提示", f"{origin}是空的。")
            return
        self._set_status("正在解析输入…")
        self.report(f"输入类型识别：{sources.describe(text)}")

        def job():
            native, label = sources.load_text(text, self.report)
            self.root.after(0, self._store, native, f"{label}（{origin}）")

        self._thread(job)

    def _choose_file(self) -> None:
        path = filedialog.askopenfilename(
            title="选择雀魂牌谱 JSON / 采集结果",
            filetypes=[("JSON / 文本", "*.json *.txt *.mjson"),
                       ("所有文件", "*.*")],
            initialdir=str(ROOT),
        )
        if not path:
            return

        def job():
            native, label = sources.load_file(path, self.report)
            self.root.after(0, self._store, native, f"{label}（{Path(path).name}）")

        self._thread(job)

    def _import_clipboard(self) -> None:
        self._import_text(self._clipboard(), "剪贴板")

    def _clear_input(self) -> None:
        self.native = None
        self.var_link.set("")
        self.lbl_link.configure(text="链接：未解析", foreground="#0a6")
        self.lbl_source.configure(text="当前输入：尚未导入")
        self.var_status.set("① 请先导入牌谱数据")
        self._log("已清空输入。")

    # ------------------------------------------------------------------
    # 取数辅助
    # ------------------------------------------------------------------
    def _uuid_for_capture(self) -> str:
        text = self.var_link.get().strip()
        if text:
            try:
                return parse_link(text).uuid
            except ConvertError:
                pass
        if self.native:
            head = self.native.get("head") or {}
            return str(head.get("uuid") or "")
        return ""

    def _copy_script(self) -> None:
        uuid = self._uuid_for_capture()
        if not uuid:
            messagebox.showinfo("需要牌谱 ID",
                                "请先在「牌谱链接 / UUID」填入链接，或先导入一份牌谱 JSON。")
            return
        script = bc.capture_script(uuid)
        self._set_clipboard(script)
        self.last_clipboard = script
        self.watch_until = time.monotonic() + 300
        self._log(f"✓ 采集脚本已复制（{len(script)} 字符，UUID {uuid}）。")
        self._log("请在已登录的雀魂网页 F12 → Console 粘贴运行；工具会自动等待回传（5 分钟）。")
        self._set_status("等待网页回传采集帧…")
        self.root.after(800, self._poll_clipboard)

    def _poll_clipboard(self) -> None:
        if time.monotonic() > self.watch_until:
            self._log("等待采集帧超时；可改用「从剪贴板导入」或本地文件。")
            self._set_status("采集等待已结束")
            return
        text = self._clipboard()
        if text and text != self.last_clipboard and liqi.is_capture_payload(text):
            self.last_clipboard = text
            self.watch_until = 0
            self._log("✓ 检测到采集帧，自动导入并开始转换。")
            formats = self._formats()
            out_dir = self.var_out.get().strip() or str(DEFAULT_OUT)
            link_text = self.var_link.get().strip()
            perspective = self._perspective()

            def job():
                native, label = sources.load_text(text, self.report)
                self.root.after(0, self._store, native, f"{label}（自动采集）")
                result = convert(native=native, formats=formats, out_dir=out_dir,
                                 link_text=link_text, perspective=perspective,
                                 progress=self.report)
                self.root.after(0, self._show_result, result)

            self._thread(job)
            return
        self.root.after(800, self._poll_clipboard)

    def _auto_capture(self) -> None:
        ok, msg = bc.playwright_status()
        if not ok:
            messagebox.showinfo("需要安装可选组件", msg)
            self._log("Playwright 未安装：" + msg.replace("\n", " "))
            return
        uuid = self._uuid_for_capture()
        if not uuid:
            messagebox.showinfo("需要牌谱 ID", "请先填入牌谱链接或 UUID。")
            return
        share_url = f"https://game.maj-soul.com/1/?paipu={uuid}"
        profile = ROOT / "browser_profile"
        formats = self._formats()
        out_dir = self.var_out.get().strip() or str(DEFAULT_OUT)
        link_text = self.var_link.get().strip()
        perspective = self._perspective()

        def job():
            native = bc.fetch_with_playwright(share_url, profile, 120, self.report)
            self.root.after(0, self._store, native, "Playwright 自动采集")
            result = convert(native=native, formats=formats, out_dir=out_dir,
                             link_text=link_text, perspective=perspective,
                             progress=self.report)
            self.root.after(0, self._show_result, result)

        self._thread(job)

    def _show_help(self) -> None:
        messagebox.showinfo("采集脚本粘贴位置", bc.CONSOLE_HELP)

    # ------------------------------------------------------------------
    # 转换
    # ------------------------------------------------------------------
    def _choose_out(self) -> None:
        path = filedialog.askdirectory(title="选择输出目录", initialdir=self.var_out.get())
        if path:
            self.var_out.set(path)

    def _open_out(self) -> None:
        path = Path(self.var_out.get()).expanduser()
        path.mkdir(parents=True, exist_ok=True)
        try:
            if sys.platform.startswith("win"):
                os.startfile(str(path))  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.run(["open", str(path)], check=False)
            else:
                subprocess.run(["xdg-open", str(path)], check=False)
        except OSError as exc:
            self._log(f"打开目录失败：{exc}")

    def _formats(self) -> list[str]:
        return [f for f in ALL_FORMATS if self.format_vars[f].get()]

    def _perspective(self) -> int | None:
        idx = VIEW_OPTIONS.index(self.var_view.get()) if self.var_view.get() in VIEW_OPTIONS else 0
        return None if idx == 0 else idx - 1

    def _on_convert(self) -> None:
        formats = self._formats()
        if not formats:
            messagebox.showinfo("提示", "请至少勾选一种转换格式。")
            return
        native = self.native
        link_text = self.var_link.get().strip()
        if native is None:
            # 允许直接把 JSON / base64 粘在链接框里
            if link_text and (sources.describe(link_text) != "无法识别的输入"):
                try:
                    native, label = sources.load_text(link_text, self.report)
                    self._store(native, label)
                except ConvertError:
                    native = None
        if native is None:
            messagebox.showinfo(
                "请先导入牌谱",
                "牌谱链接只含对局 ID，需要牌谱数据才能转换。\n\n"
                "请用「选择牌谱文件…」/「从剪贴板导入」导入已导出的雀魂牌谱 JSON，\n"
                "或用「复制采集脚本」在已登录网页里取数。"
            )
            return

        out_dir = self.var_out.get().strip() or str(DEFAULT_OUT)
        perspective = self._perspective()
        name_hint = ""
        try:
            name_hint = parse_link(link_text).safe_name
        except ConvertError:
            pass

        def job():
            self.root.after(0, self._set_status, "正在转换…")
            result = convert(
                native=native, formats=formats, out_dir=out_dir,
                link_text=link_text, perspective=perspective,
                name_hint=name_hint, progress=self.report,
            )
            self.root.after(0, self._show_result, result)

        self._thread(job)

    def _show_result(self, result) -> None:
        self._log("─" * 60)
        for line in result.summary_text.splitlines():
            self._log(line)
        self._log(f"输出目录：{result.out_dir}")
        for path in result.written:
            self._log(f"  · {path.name}  ({path.stat().st_size / 1024:.1f} KB)")
        if result.errors:
            self._log(f"校验发现 {len(result.errors)} 个问题：")
            for e in result.errors[:8]:
                self._log("  ! " + e)
        else:
            self._log("✓ 校验通过：结构、牌码、局数、点数均一致。")
        self._log("─" * 60)
        self._set_status(f"✓ 完成：{len(result.written)} 个文件已写入")
        messagebox.showinfo(
            "转换完成",
            f"已生成 {len(result.written)} 个文件：\n\n"
            + "\n".join(f"  {p.name}" for p in result.written)
            + f"\n\n目录：{result.out_dir}"
            + (f"\n\n校验提示：{len(result.errors)} 项" if result.errors else "\n\n校验通过。"),
        )

    def _on_close(self) -> None:
        _save_config({
            "last_link": self.var_link.get().strip(),
            "out_dir": self.var_out.get().strip(),
            "view_index": VIEW_OPTIONS.index(self.var_view.get())
            if self.var_view.get() in VIEW_OPTIONS else 0,
            "formats": {f: bool(v.get()) for f, v in self.format_vars.items()},
        })
        self.root.destroy()


def run() -> None:
    root = tk.Tk()
    App(root)
    root.mainloop()
