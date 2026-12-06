# 雀魂牌谱 → 通用 JSON 转换工具

把雀魂 `?paipu=` 牌谱链接对应的对局，转换成三种通用 JSON 格式。**带图形界面**、**纯离线转换**、**只处理四人麻将**。

- 零第三方依赖：只用 Python 标准库（GUI 用 tkinter），二进制协议解码由 `vendor/liqi.json` 描述符驱动
- 一次解码，三种输出共用一份归一化事件流（IR），避免 N×M 转换
- 不模拟客户端登录、不注入游戏进程、不挂代理、不批量爬取

## 界面示意

![工具界面示意图](docs/ui_preview.svg)

界面分三块：**① 输入牌谱**（链接解析 / 文件导入 / 剪贴板导入 / 采集辅助）→ **② 转换选项**（三种格式多选、主视角、输出目录）→ **③ 运行日志与结果**（实时进度、校验结论、输出路径）。

---

## 功能

### 三种输出格式（可任意多选）

| 格式 | 文件 | 说明 |
|---|---|---|
| **MJAI NDJSON** | `game.mjson` | 每行一个事件：`start_game` / `start_kyoku` / `tsumo` / `dahai` / `chi` `pon` `daiminkan` `ankan` `kakan` / `reach` `reach_accepted` / `dora` / `hora` `ryukyoku` / `end_kyoku` / `end_game`。Mortal、mjai-reviewer、akochan、riichi.dev 通用 |
| **天凤 tenhou.net/6** | `tenhou6.json` | 每局 17 槽数组 + `title` / `name` / `rule`，可直接喂天凤牌谱编辑器、Naga |
| **雀魂原生 JSON** | `native.json` | `GetPaipuJSON.js` 风格的 `head + data.data.actions`，**无损归档**，便于日后重新转换 |

另始终生成 `meta.json`：对局摘要、玩家（按真实座位排序）、局数、最终点数、校验提示。

输出目录结构：

```
out/<牌谱UUID>/
  ├─ game.mjson      每行一个 MJAI 事件
  ├─ tenhou6.json    天凤牌谱 JSON
  ├─ native.json     雀魂原生（无损）
  └─ meta.json       对局摘要
```

**主视角**：默认「全知」（四家手牌都可见，适合归档）；下拉改成东/南/西/北后，MJAI 输出标准单视角日志（其余三家 `tehais` 与 `tsumo.pai` 变 `?`），可直接喂给 mjai-reviewer 做指定座位复盘。

### 输入来源

牌谱链接里**只有对局 UUID，不含牌谱内容**。雀魂官方没有公开牌谱端点，国服还会拦截第三方客户端请求（实测：匿名 `1004`、账号密码 `151`、Access Token `109`、脚本构造的 `fetchGameRecord` `151`）。所以本工具**不模拟登录**，数据用以下方式获得：

1. **文件导入（推荐）**：用导出脚本拿到雀魂牌谱 JSON，点「选择牌谱文件…」导入
2. **剪贴板导入**：粘贴牌谱 JSON / 采集帧 JSON / 纯 base64 响应帧
3. **采集脚本（辅助）**：点「复制采集脚本」→ 在**已登录**的雀魂网页 `F12 → Console` 粘贴运行 → 在网页里点开该局牌谱进入回放。脚本只监听**网页自己发出的** `fetchGameRecord` 响应帧（被动模式，不依赖 `net` / `app` / `GameMgr`），回传的 base64 会被工具自动接收并开始转换。点「粘贴位置说明」看详细步骤
4. **自动采集（可选）**：安装 `playwright` + Chromium 后点「自动采集」，用持久化浏览器 profile 打开链接并监听 WebSocket；首次需自己在弹出的浏览器里登录一次

> 合规：以上路径只是"借用你自己已登录的官方网页会话读取一份牌谱"，仅供个人单份低频使用，请遵守雀魂服务协议。

---

## 快速开始

仓库**只提交源码**，不含 Python 运行时。首次使用需本地准备一个带 tkinter 的 Python 3.11+：

```bat
python -m venv .venv
```

然后双击 `run.bat`（带控制台，出错会暂停并显示原因）或 `run_silent.bat`（无控制台）。也可命令行：

```bat
.venv\Scripts\python.exe main.py
```

`run.bat` 把启动输出写到 `logs\startup.log`，Python 非 0 退出时会自动打印日志并暂停，不会一闪而过。排错请用 `run.bat`。若本机已有随工程附带的 `runtime\`（精简 Python 3.11 + tkinter），可用 `runtime\python.exe -m venv .venv` 重建，拷到别的机器即可直接用。

### 命令行

```bat
:: 用本地牌谱 JSON 生成三种格式
.venv\Scripts\python.exe cli.py paipu.json --format mjai,tenhou6,native --out ./out

:: 指定链接补充 UUID / 视角元数据，只输出 MJAI 单视角
.venv\Scripts\python.exe cli.py "https://game.maj-soul.com/1/?paipu=..._a123" ^
    --json paipu.json --format mjai --view 1

:: 用持久化浏览器自动采集
.venv\Scripts\python.exe cli.py "<链接>" --playwright --format mjai,tenhou6
```

`--view auto`（默认）输出全知日志；`0/1/2/3` 输出对应座位的单视角日志。

---

## 仓库文件说明

`.gitignore` 已配置：仓库只保留**源码、协议描述符、测试、示例、文档**，运行时、缓存、运行产物、本地配置与个人数据都不会上传。

| 上传 | 内容 |
|---|---|
| `paipu_tool/` | 12 个核心模块（链接解析 / protobuf / IR / 三种输出 / 校验 / GUI / 采集） |
| `main.py` `cli.py` | 图形界面入口、命令行入口 |
| `run.bat` `run_silent.bat` | 启动脚本（CRLF + 纯 ASCII） |
| `vendor/liqi.json` `vendor/liqi.proto` | 协议描述符与 proto（解码必需） |
| `tests/` | 冒烟测试 |
| `samples/example_paipu.json` | 可直接试跑的示例牌谱（2 局） |
| `docs/ui_preview.svg` | 界面示意图 |
| `README.md` `.gitignore` | 文档与忽略规则 |

| 不上传（被忽略） | 原因 |
|---|---|
| `.venv/` `runtime/` | Python 运行时，体积大、可重建 |
| `__pycache__/` `*.pyc` | 编译缓存 |
| `out/` `logs/` | 运行产物，含个人牌谱数据 |
| `config.json` `settings.json` | 本地路径、链接、偏好 |
| `browser_profile/` `paipu_cache/` | 浏览器登录态、缓存 |
| `.workbuddy/` | 项目内部工作记录 |

---

## 技术方案

```
链接/文件/剪贴板/采集帧
        │
        ▼  link.py        UUID、匿名谱反编码(_2)、_a 视角、服务器
        ▼  sources.py     输入判定、剪贴板
        ▼  liqi.py        零依赖 protobuf：Wrapper / 帧 / ResGameRecord
        │                 (data_url 下载 + gzip、version 0/210715 兼容)
        ▼  ir.py          归一化四人麻将事件流（Record* → MJAI 风格事件）
        ├──────────┬──────────┐
        ▼          ▼          ▼
     MJAI       天凤 17 槽   雀魂原生无损
        └──────────┴──────────┘
        ▼  validate.py   结构 / 牌码 / 局数 / 点数守恒
        ▼  convert.py    落盘 + 摘要
```

- **零依赖 protobuf**：`vendor/liqi.json`（protobuf.js 描述符，723 个消息 / 2552 字段）驱动 `pb.py` 的通用 wire-format 编解码器，含 varint / fixed / packed repeated / 内嵌消息。协议改版只需替换 `liqi.json`，不用重新生成 `liqi_pb2.py`
- **匿名牌谱**：按 `MatchDecode.py` 的 36 进制字符位移算法反编码（`OFFSET=17`，按位偏移）
- **牌编码**：雀魂 `0m/1z` → MJAI `5mr/E` → 天凤 `51/41`；赤宝牌、摸切 `60`、立直 `r` 前缀、吃碰杠副露字符串统一处理
- **玩家座位**：`head.accounts` / `head.result.players` 在雀魂里是**乱序**的，`ir.py` 按 `seat` 字段重排，避免玩家名与手牌错位
- **三人麻将**：`accounts` / `scores` 长度、`RecordBaBei` 任一命中即报「只处理四人麻将」，不输出半份错误数据
- **校验**：MJAI 每行合法 JSON、事件白名单、首尾 `start_game`/`end_game`、起手 4×13；天凤每局 17 槽；IR 检查同种牌 ≤ 4、牌码合法、点数变化一致

---

## 已知限制

- 只做标准四人立直麻将；血战到底、换三张等特殊模式的 `Record*` 会跳过并写入 `meta.json` 的 `warnings`
- `RecordDiscardTile.moqie` 在部分导出里对庄家开局第一打记为 `false`，工具用「打出的牌 == 刚摸的牌」补齐摸切判断；极少数情形只影响 `tsumogiri` 标记
- 天凤输出的里宝牌指示槽位暂留空
- MJAI 的 `hora` / `ryukyoku` 不含详细役种与点数（在 `meta.json` 与天凤 result 里）
- 不读取游戏安装目录、不实时联机、不做 AI 复盘、不自动打牌

---

## 测试

```bat
.venv\Scripts\python.exe tests\smoke.py          :: 端到端：真实 protobuf 字节 → 三种输出
.venv\Scripts\python.exe tests\smoke_ui_cli.py   :: 界面 / CLI / Node 模拟采集脚本
```

测试用 `pb.encode_message()` 构造真实 Liqi 二进制帧（含吃碰杠、立直、暗杠、和牌、荒牌流局、两局连打），覆盖协议解码、链接解析、匿名谱反编码、四种输入源、三种输出、单视角、三人麻将拦截与乱序玩家座位。

主要参考资料：`Fat-pig-Cui/misc-code`（牌谱结构 / `MatchDecode.py` / `GetPaipuJSON.js`）、mjai.app 协议与 `mjai-reviewer`、`pymahjong/paipu_tenhou_json.py`（天凤 17 槽编码）、`Equim-chan/tensoul-py`。
