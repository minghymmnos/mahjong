"""可选取数辅助（不影响离线转换主流程）。

国服对第三方客户端构造的 fetchGameRecord 请求返回 151，账号密码登录 151、
Access Token 109，所以工具不模拟登录。这里提供两条**借用官方网页已登录会话**
的路径：

A. :func:`capture_script` —— 生成一段零依赖 JS，粘贴到已登录网页的 F12
   Console。它 hook WebSocket，等**网页自己**发出 fetchGameRecord 请求时
   记住 msg_id，截获对应响应帧并回传 base64。不依赖 net/app/GameMgr，
   也不会因为 151 中断。

B. :func:`fetch_with_playwright` —— 可选的高级路径，需要额外安装
   ``playwright`` + Chromium。用持久化 profile 打开牌谱链接，直接监听
   WebSocket 帧；首次需用户自己在该浏览器里登录一次。
"""

from __future__ import annotations

import base64
import json
from pathlib import Path
from typing import Callable

from . import ConvertError, liqi

ProgressCB = Callable[[str], None]

CONSOLE_HELP = """【粘贴位置】
1. 在已登录的雀魂网页按 F12（或 Ctrl+Shift+J）打开开发者工具
2. 点顶部「控制台 / Console」标签
3. 点最下面带 > 的输入行（不是地址栏、不是聊天框）
4. Chrome/Edge 首次会拦截粘贴：先手动输入 allow pasting 并回车
5. 再 Ctrl+V 粘贴脚本、按 Enter

【脚本做了什么】
它不读取账号密码、不模拟登录，只监听网页自己的网络帧。若一直停住，
请在网页里点开你想转换的那局「牌谱」并进入回放，让页面自己发起请求。
30 秒后会把诊断自动复制到剪贴板，直接粘贴回工具即可。
"""

_BROWSER_SCRIPT = r"""(function (cfg) {
  "use strict";
  var ID = cfg.id, REQ = cfg.request, UUID = cfg.uuid;
  var done = false, sockets = [], watch = {}, errors = [], sent = {}, outbound = 0;
  var copyFn = null;
  try { if (typeof copy === "function") copyFn = copy; } catch (e) {}

  function readVarint(u8, i) {
    var v = 0, mul = 1, b;
    do {
      if (i >= u8.length) return null;
      b = u8[i++]; v += (b & 0x7f) * mul; mul *= 128;
    } while (b & 0x80);
    return [v, i];
  }
  function wrapperName(u8, off) {
    if (!u8 || u8.length <= off || u8[off] !== 0x0a) return "";
    var r = readVarint(u8, off + 1); if (!r) return "";
    var s = "", i = r[1], end = Math.min(i + r[0], u8.length);
    for (; i < end; i++) s += String.fromCharCode(u8[i]);
    return s;
  }
  function b64ToU8(s) {
    var b = atob(s), n = b.length, u = new Uint8Array(n);
    for (var i = 0; i < n; i++) u[i] = b.charCodeAt(i);
    return u;
  }
  function u8ToB64(u) {
    var s = "";
    for (var i = 0; i < u.length; i++) s += String.fromCharCode(u[i]);
    return btoa(s);
  }
  function toU8(d) {
    if (d instanceof ArrayBuffer) return Promise.resolve(new Uint8Array(d));
    if (d instanceof Uint8Array) return Promise.resolve(d);
    if (typeof Blob !== "undefined" && d instanceof Blob)
      return d.arrayBuffer().then(function (b) { return new Uint8Array(b); });
    return Promise.resolve(null);
  }
  function copyText(text, okMsg) {
    if (copyFn) {
      try { copyFn(text); console.log(okMsg); return; }
      catch (e) { console.warn("[牌谱采集] copy() 失败，尝试其它方式：", e); }
    }
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { console.log(okMsg); })
          .catch(function (e) { manual(text, e); });
        return;
      }
    } catch (e) {}
    manual(text, null);
  }
  function manual(text, err) {
    console.warn("[牌谱采集] 自动复制失败，请手动复制下面这一行：", err || "");
    console.log(text);
  }
  function finish(u8) {
    if (done) return;
    done = true;
    var payload = JSON.stringify({ __mjai_capture__: 1, uuid: UUID, frame: u8ToB64(u8) });
    copyText(payload, "[牌谱采集] 成功：响应帧已复制到剪贴板，工具会自动接收。");
  }
  function noteRequest(data) {
    var u8 = null;
    if (data instanceof Uint8Array) u8 = data;
    else if (data instanceof ArrayBuffer) u8 = new Uint8Array(data);
    else if (typeof Blob !== "undefined" && data instanceof Blob) {
      data.arrayBuffer().then(function (b) { noteRequest(b); }).catch(function () {});
      return;
    }
    if (!u8 || u8.length < 4 || u8[0] !== 2) return;
    var name = wrapperName(u8, 3);
    if (name.indexOf("fetchGameRecord") >= 0) {
      var mid = u8[1] | (u8[2] << 8);
      watch[mid] = 1; outbound++;
      console.log("[牌谱采集] 已记录网页自身牌谱请求 msg_id=" + mid);
    }
  }
  function inspect(ev) {
    if (done) return;
    toU8(ev && ev.data).then(function (u8) {
      if (!u8 || u8.length < 4 || u8[0] !== 3) return;
      var mid = u8[1] | (u8[2] << 8);
      if (mid !== ID && !watch[mid]) return;
      // 12 字节左右的短帧是 ResGameRecord{error{code}}，只警告不结束
      if (u8.length < 32) {
        console.warn("[牌谱采集] 忽略错误响应帧（" + u8.length + " 字节），继续等待网页自身请求。");
        return;
      }
      finish(u8);
    }).catch(function () {});
  }
  function hook(ws) {
    try {
      ws.addEventListener("message", inspect);
      var prev = ws.onmessage;
      ws.onmessage = function (ev) {
        try { inspect(ev); } catch (e) {}
        if (prev) return prev.call(this, ev);
      };
    } catch (e) { console.warn("[牌谱采集] 监听连接失败：", e); }
  }
  function register(ws) {
    if (done || !ws || sockets.indexOf(ws) >= 0) return;
    sockets.push(ws); hook(ws);
    console.log("[牌谱采集] 已捕获连接：", (ws.url || "").slice(0, 90));
  }
  function sendFallback() {
    if (done || outbound > 0) return;
    var u8 = b64ToU8(REQ), n = 0;
    for (var i = 0; i < sockets.length; i++) {
      var ws = sockets[i];
      if (sent[ws.url]) continue;
      try { if (ws.readyState === 1) { ws.send(u8); sent[ws.url] = 1; n++; } }
      catch (e) {}
    }
    if (n) console.log("[牌谱采集] 未发现网页自身请求，已尝试补发一次（若被 151 拒绝请点开牌谱回放）。");
  }
  function diagnose() {
    if (done) return;
    var conns = sockets.map(function (s) { return s.readyState + " " + (s.url || ""); });
    var page = "unknown";
    try { page = (location.href || "").slice(0, 160); } catch (e) {}
    var report = "[牌谱采集] 30 秒未拿到牌谱\n" +
      "当前页面：" + page + "\n" +
      "捕获连接：" + JSON.stringify(conns) + "\n" +
      "网页自身牌谱请求数：" + outbound + "\n" +
      "提示：请在网页里点开该局牌谱进入回放，让页面自己请求牌谱。";
    console.warn(report);
    copyText(report, "[牌谱采集] 诊断已复制到剪贴板，直接粘贴发回即可。");
  }

  var proto = WebSocket.prototype, origSend = proto.send;
  proto.send = function () {
    try { register(this); noteRequest(arguments[0]); } catch (e) {}
    return origSend.apply(this, arguments);
  };
  try {
    var OrigWS = window.WebSocket;
    function WrappedWS() {
      var ws = Reflect.construct(OrigWS, Array.prototype.slice.call(arguments));
      register(ws); return ws;
    }
    WrappedWS.prototype = OrigWS.prototype;
    ["CONNECTING", "OPEN", "CLOSING", "CLOSED"].forEach(function (k) {
      try { WrappedWS[k] = OrigWS[k]; } catch (e) {}
    });
    window.WebSocket = WrappedWS;
  } catch (e) {}

  setTimeout(sendFallback, 3000);
  setTimeout(diagnose, 30000);
  setTimeout(function () { if (!done) { try { WebSocket.prototype.send = origSend; } catch (e) {} } }, 90000);
  console.log("[牌谱采集] 已启动（只监听网页自身请求，不依赖页面内部对象）。");
})(__CFG__);"""


def capture_script(game_uuid: str,
                   version: str = liqi.DEFAULT_WEB_VERSION) -> str:
    """生成可粘贴到 F12 Console 的采集脚本。"""
    frame = liqi.build_fetch_frame(game_uuid, version)
    cfg = {
        "id": liqi.CAPTURE_MSG_ID,
        "request": base64.b64encode(frame).decode("ascii"),
        "uuid": game_uuid,
    }
    return _BROWSER_SCRIPT.replace("__CFG__", json.dumps(cfg, ensure_ascii=False))


def playwright_status() -> tuple[bool, str]:
    try:
        import playwright.sync_api  # noqa: F401
    except ImportError:
        return False, ("未安装 playwright。可在命令行执行：\n"
                       "  .venv\\Scripts\\pip.exe install playwright\n"
                       "  .venv\\Scripts\\playwright.exe install chromium\n"
                       "安装后重启工具即可使用「自动采集」；也可以改用「复制采集脚本」。")
    return True, "playwright 已安装"


def _frame_payload(payload) -> bytes | None:
    if isinstance(payload, (bytes, bytearray)):
        return bytes(payload)
    if isinstance(payload, str):
        return payload.encode("latin-1", errors="replace")
    return None


def fetch_with_playwright(share_url: str,
                          profile_dir: str | Path,
                          timeout: float = 120,
                          progress: ProgressCB | None = None) -> dict:
    """用持久化浏览器会话自动截获响应帧，返回原生牌谱 JSON。

    首次使用会在弹出的浏览器里要求用户手动登录一次（真实浏览器、真实会话），
    之后 profile 会保留登录态。
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise ConvertError(playwright_status()[1]) from exc

    profile = Path(profile_dir).expanduser()
    profile.mkdir(parents=True, exist_ok=True)
    captured: list[bytes] = []
    pending: dict[int, str] = {}

    def report(text: str) -> None:
        if progress:
            progress(text)

    report("正在启动浏览器（首次请手动登录雀魂网页）…")
    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=str(profile),
            headless=False,
            viewport={"width": 1280, "height": 800},
        )
        page = context.pages[0] if context.pages else context.new_page()

        def on_websocket(ws):
            def on_sent(frame):
                raw = _frame_payload(frame.payload)
                if not raw or len(raw) < 4 or raw[0] != 2:
                    return
                try:
                    name, _ = liqi.unwrap(raw[3:])
                except Exception:
                    return
                if "fetchGameRecord" in (name or ""):
                    mid = int.from_bytes(raw[1:3], "little")
                    pending[mid] = name
                    report(f"检测到网页牌谱请求 msg_id={mid}")

            def on_received(frame):
                raw = _frame_payload(frame.payload)
                if not raw or len(raw) < 4 or raw[0] != 3:
                    return
                mid = int.from_bytes(raw[1:3], "little")
                if mid not in pending and mid != liqi.CAPTURE_MSG_ID:
                    return
                if len(raw) < 32:
                    report(f"忽略错误响应帧 msg_id={mid}（{len(raw)} 字节）")
                    return
                captured.append(raw)
                report("已截获牌谱响应帧")

            ws.on("framesent", on_sent)
            ws.on("framereceived", on_received)

        page.on("websocket", on_websocket)
        try:
            page.goto(share_url, wait_until="domcontentloaded", timeout=45000)
        except Exception as exc:  # noqa: BLE001
            report(f"页面打开提示：{exc}")

        report("等待网页自身发起牌谱请求（请在页面里点开该局牌谱）…")
        elapsed = 0.0
        while not captured and elapsed < timeout:
            page.wait_for_timeout(500)
            elapsed += 0.5
        context.close()

    if not captured:
        raise ConvertError(
            f"{timeout:.0f} 秒内没有截获牌谱响应。请确认：\n"
            "  1) 浏览器里已登录雀魂账号；\n"
            "  2) 打开的是有效的牌谱链接，并在页面里点开该局回放；\n"
            "  3) 或改用「复制采集脚本」/ 直接导入已导出的牌谱 JSON。"
        )
    payload = json.dumps({
        liqi.CAPTURE_MARKER: 1,
        "uuid": "",
        "frame": base64.b64encode(captured[0]).decode("ascii"),
    })
    return liqi.decode_capture(payload, progress)
