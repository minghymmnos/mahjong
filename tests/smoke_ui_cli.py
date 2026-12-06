"""界面 / 命令行 / 浏览器采集脚本的补充冒烟测试。

* tkinter 界面可构造、三种格式可勾选、视角映射正确
* CLI 能把牌谱 JSON 文件转成三个输出
* Node 模拟：采集脚本的「被动截获」链路真的能拿到响应帧
"""

from __future__ import annotations

import base64
import json
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from paipu_tool import liqi, sources                     # noqa: E402
from paipu_tool.emitters import ALL_FORMATS              # noqa: E402
from smoke import UUID, build_paipu_bytes, capture_payload  # noqa: E402

NODE_SIM = r"""
const fs = require('fs');
const cfg = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
let copied = null;
global.copy = function (t) { copied = t; };
global.window = global;
global.location = { href: 'https://game.maj-soul.com/1/?paipu=' + cfg.uuid };
global.navigator = {};
global.atob = s => Buffer.from(s, 'base64').toString('binary');
global.btoa = s => Buffer.from(s, 'binary').toString('base64');
const logs = [];
const realLog = console.log, realWarn = console.warn;
console.log = function () { logs.push(Array.from(arguments).join(' ')); };
console.warn = function () { logs.push(Array.from(arguments).join(' ')); };

class FakeWS {
  constructor(url) {
    this.url = url; this.readyState = 1; this.listeners = {};
    FakeWS.all.push(this);
  }
  addEventListener(t, f) { (this.listeners[t] || (this.listeners[t] = [])).push(f); }
  send(d) { this.lastSent = d; }
  emit(d) {
    const ev = { data: d };
    (this.listeners['message'] || []).forEach(f => f(ev));
    if (this.onmessage) this.onmessage(ev);
  }
}
FakeWS.all = [];
FakeWS.CONNECTING = 0; FakeWS.OPEN = 1; FakeWS.CLOSING = 2; FakeWS.CLOSED = 3;
global.WebSocket = FakeWS;

const script = fs.readFileSync(process.argv[3], 'utf8');
eval(script);

const req = new Uint8Array(Buffer.from(cfg.request, 'base64'));
const res = new Uint8Array(Buffer.from(cfg.response, 'base64'));
const ws = new WebSocket('wss://route-1.maj-soul.com/gateway');
ws.send(req);                 // 页面自己发出 fetchGameRecord
ws.emit(res);                 // 服务器返回匹配 msg_id 的响应

setTimeout(function () {
  const result = {
    copied: copied,
    logs: logs,
    sockets: FakeWS.all.length,
  };
  realLog('__RESULT__' + JSON.stringify(result));
  process.exit(0);
}, 200);
"""


def test_gui() -> None:
    import tkinter as tk
    from paipu_tool.gui import App, VIEW_OPTIONS

    root = tk.Tk()
    root.withdraw()
    try:
        app = App(root)
        root.deiconify()
        root.update()
        assert root.winfo_width() >= 700 and root.winfo_height() >= 600, (
            root.winfo_width(), root.winfo_height()
        )
        assert app.log_text.winfo_ismapped(), "日志区未渲染"
        root.withdraw()
        assert set(app.format_vars.keys()) == set(ALL_FORMATS)
        assert len(app._formats()) == 3
        app.format_vars["tenhou6"].set(False)
        assert app._formats() == ["mjai", "native"]
        app.format_vars["tenhou6"].set(True)
        assert app._perspective() is None
        app.var_view.set(VIEW_OPTIONS[3])
        assert app._perspective() == 2
        app.var_link.set(f"https://game.maj-soul.com/1/?paipu={UUID}_a1002")
        app._parse_link()
        assert UUID in app.lbl_link.cget("text")
        print("  tkinter 界面构造与选项：OK")
    finally:
        root.destroy()


def test_cli() -> None:
    native = liqi.decode_capture(capture_payload(build_paipu_bytes()))
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / "paipu.json"
        src.write_text(json.dumps(native, ensure_ascii=False), encoding="utf-8")
        out = Path(tmp) / "out"
        proc = subprocess.run(
            [sys.executable, str(ROOT / "cli.py"), str(src),
             "--format", ",".join(ALL_FORMATS), "--out", str(out)],
            capture_output=True, text=True, cwd=str(ROOT), timeout=120,
        )
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        names = sorted(p.name for p in out.rglob("*.json")) + sorted(
            p.name for p in out.rglob("*.mjson")
        )
        for expected in ("game.mjson", "tenhou6.json", "native.json", "meta.json"):
            assert expected in names, (expected, names)
        assert "校验通过" in proc.stdout, proc.stdout
        print("  CLI 全格式转换：OK")


def test_browser_script_passive() -> None:
    node = shutil.which("node")
    if not node:
        print("  Node 不可用，跳过采集脚本模拟")
        return
    from paipu_tool.browser_capture import capture_script

    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        msg_id = 0x1234
        req = liqi.build_fetch_frame(UUID, msg_id=msg_id)
        resp = bytearray(build_paipu_bytes())
        resp[0] = 3
        resp[1:3] = struct.pack("<H", msg_id)
        resp = bytes(resp)

        cfg = {
            "uuid": UUID,
            "request": base64.b64encode(req).decode("ascii"),
            "response": base64.b64encode(resp).decode("ascii"),
        }
        cfg_path = tmp / "cfg.json"
        cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
        script_path = tmp / "script.js"
        script_path.write_text(capture_script(UUID), encoding="utf-8")
        sim_path = tmp / "sim.js"
        sim_path.write_text(NODE_SIM, encoding="utf-8")

        proc = subprocess.run(
            [node, str(sim_path), str(cfg_path), str(script_path)],
            capture_output=True, text=True, timeout=30,
        )
        assert proc.returncode == 0, (proc.stdout, proc.stderr)
        marker = "__RESULT__"
        line = next((l for l in proc.stdout.splitlines() if l.startswith(marker)), "")
        assert line, proc.stdout
        result = json.loads(line[len(marker):])
        assert result["sockets"] >= 1
        assert any("已记录网页自身牌谱请求" in l for l in result["logs"]), result["logs"]
        assert result["copied"] and "__mjai_capture__" in result["copied"], result
        decoded = liqi.decode_capture(result["copied"])
        assert decoded["head"]["uuid"] == UUID
        print("  Node 模拟被动采集（页面自身请求 → 截获 → 解码）：OK")


def main() -> int:
    print("=== 界面 / CLI / 采集脚本 补充测试 ===")
    test_gui()
    test_cli()
    test_browser_script_passive()
    print("=== 全部通过 ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
