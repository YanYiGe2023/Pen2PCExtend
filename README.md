# Pen2PCExtend

把电脑（Windows / macOS）的**实时状态**和**正在播放的音乐**投屏到**作业帮词典笔 S2 / S2 Pro** 的小屏幕上。

电脑端跑一个零依赖的 HTTP 服务，词典笔端轮询该服务并直接把内容画到 Linux framebuffer（`/dev/fb0`）上。两端通过局域网 HTTP 通信，词典笔端内置防熄屏策略，可长时间常驻显示。

## 功能概览

- **状态面板**：电池百分比与充电状态、CPU 使用率、内存占用（含已用 / 总量）。
- **音乐面板**：封面、标题 / 歌手 / 专辑与播放进度；播放或暂停时显示，停止后回退到状态面板。
- **触摸操作**：音乐面板底部提供图标按钮（上曲 / 播放暂停 / 下曲 / 音量减 / 音量加），使用 `Pen/icons/` 单色图标资源，点击后异步调用电脑端 `/control`，按钮高亮并显示 `OK` / `ERR` 反馈。
- **播放控制**：HTTP `/control` 接口支持音量加减 / 设值 / 静音、播放 / 暂停、上下曲、进度跳转；默认优先控制 LX Music，不可用时回退系统媒体中心与系统音量。
- **音乐来源**：默认 `auto`（LX Music 开放 API 优先，封面取 `picUrl` 更可靠；不可用时回退 macOS `nowplaying-api`）。
- **防熄屏**：周期性刷新屏幕、设置背光，并阻止原厂深度休眠。
- **字体可替换**：把 `ttf/otf/ttc` 放进 `Pen/fonts/` 即被自动使用，无需改代码。

> 实现原理、目录结构、接口字段等见 [技术实现文档](TECHNICAL.md)。

## 运行效果

词典笔真机截图（560×170）：

**状态面板**（未播放音乐时）

![词典笔状态面板](screenshot.png)

**音乐面板**（播放中自动切换，含封面 / 曲目 / 进度与五个触摸图标按钮；停止后回退到状态面板）

![词典笔音乐面板](screenshot-music.png)

---

## 环境要求

| 端 | 系统 | Python | 依赖 |
| --- | --- | --- | --- |
| 电脑端 | Windows / macOS | Python 3 | 标准库；默认需开启 LX Music 开放 API（封面可靠），macOS 回退需 `nowplaying-api`；封面缩放可选 Pillow |
| 词典笔端 | 作业帮词典笔 S2 / S2 Pro（Linux，设备自带 `/opt/bin/python3`） | Python 3 | Pillow |

两端需位于同一局域网；词典笔端需可访问电脑的 `8765` 端口。

> 目标设备为**作业帮词典笔 S2 / S2 Pro**；其他词典笔或 Linux 设备理论上也可使用，但需按屏幕参数与原厂系统稍作适配，要点见 [技术实现文档](TECHNICAL.md#目标设备与适配)。

---

## 快速开始

### 1. 电脑端启动服务

在电脑上（Windows 或 macOS）运行：

```bash
python pc_status_server.py
# 或指定端口
python pc_status_server.py --port 8765
# 不需要音乐面板时
python pc_status_server.py --music-source none
```

启动后记下电脑的局域网 IP（例如 `192.168.0.107`）。服务由电脑端自行启动 / 重启，不由部署脚本管理。

### 2. Mac 上打包词典笔端

```bash
bash pack.sh
```

生成 `pen2pc_pen.tar.gz`（只含 `Pen/` 下的文件，已排除 `__pycache__`、`*.pyc`、`.DS_Store` 等）。

### 3. 词典笔端部署

把 `pen2pc_pen.tar.gz` 和 `deploy.sh` 放到词典笔的同一目录，然后执行：

```bash
sh deploy.sh --url http://192.168.0.116:8765/status
```

脚本会停止旧进程、解压覆盖、后台启动面板，并写入日志 `pc_status_dash.log`、PID 文件 `.pc_status_dash.pid` 和上次使用的 URL `.pc_status_dash.url`。不带子命令时默认执行 `deploy`，兼容旧用法。

`deploy.sh` 同时是部署 / 启动 / 停止工具：

```bash
sh deploy.sh deploy --url http://192.168.0.116:8765/status  # 停止 → 解压 → 启动（默认）
sh deploy.sh install                                         # 只停止并解压，不启动
sh deploy.sh start                                           # 只启动（未指定 --url 时沿用上次记录）
sh deploy.sh stop                                            # 只停止
sh deploy.sh restart --fps 5                                 # 停止并重启，不解压
sh deploy.sh status                                          # 查看运行状态
sh deploy.sh help                                            # 完整帮助
```

> `deploy.sh` 保持 POSIX `sh` 兼容，请用 `sh deploy.sh` 执行。

---

## 配置参考

### 电脑端 `pc_status_server.py`

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--host` | `0.0.0.0` | 监听地址 |
| `--port` | `8765` | 监听端口 |
| `--music-source` | `auto` | `auto`（默认，LX Music 优先、回退 nowplaying）/ `lx` / `nowplaying` / `none` |
| `--lx-url` | `http://127.0.0.1:23330` | LX Music 开放 API 地址 |
| `--music-interval` | `2.0` | 音乐轮询间隔（秒） |
| `--music-timeout` | `30.0` | `nowplaying-api` 回退读取超时（秒） |
| `--cover-dir` | 系统临时目录 `/pen2pc_music` | 封面临时目录 |
| `--no-control` | 关闭 | 禁用 `/control` 播放控制接口 |
| `--control-token` | 无 | 设置后调用 `/control` 需带 `token` 参数或 `X-Control-Token` 请求头 |
| `--control-timeout` | `2.0` | 控制后端超时秒数 |

> 默认需在 LX Music「设置 → 网络与开放 API」中启用（默认关闭），这样封面取 `picUrl` 才稳定；LX 未开启时 `auto` 会自动回退到 macOS 的 `nowplaying-api`（`pip install nowplaying-api`）。若只想控制系统播放器（如 Apple Music），可传 `--music-source nowplaying` 和 `/control` 的 `target=system`。

### 播放控制接口 `/control`

支持 `POST`（JSON 或表单，也可把参数放在 URL query）与 `GET`（参数放 query）；不带 `action` 的 `GET /control` 返回支持的动作列表与当前音量。

```bash
curl -X POST http://192.168.0.116:8765/control \
  -H 'Content-Type: application/json' \
  -d '{"action": "volume_up", "step": 5}'

curl -X POST 'http://192.168.0.116:8765/control?action=next'
curl 'http://192.168.0.116:8765/control?action=toggle'
```

常用 `action`（均支持别名，如 `play_pause`、`vol_up`、`skip_next`）：

| 动作 | 说明 | 附加参数 |
| --- | --- | --- |
| `volume_up` / `volume_down` | 音量加减 | `step`（1–100，默认 5） |
| `set_volume` | 设置音量 | `volume`（0–100，必填） |
| `mute` / `unmute` / `toggle_mute` | 静音控制 | — |
| `play` / `pause` / `toggle` | 播放 / 暂停 / 切换 | — |
| `next` / `prev` | 上一曲 / 下一曲 | — |
| `seek` | 跳转进度（秒） | `offset`（必填）、`delta=true` 表示相对当前进度 |

`target` 默认 `auto`：优先 LX Music 开放 API（曲目/封面/控制同源），不可用时回退系统输出音量与系统媒体中心（macOS `nowplaying-api`）。显式传 `system` 只走系统音量与系统播放器（如 Apple Music），传 `player` 仅走 LX Music。返回示例：

```json
{"ok": true, "action": "volume_up", "backend": "macos-applescript",
 "detail": "系统音量 30 -> 35%", "volume": {...}, "music": {...}}
```

>  LAN 内任何设备都能调用该接口，介意的话启动时加 `--control-token <令牌>`。

### 词典笔端 `pc_status_dash.py`

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--url` | `http://192.168.1.100:8765/status` | 状态接口地址 |
| `--music-url` | 由 `--url` 推导为 `/music` | 音乐接口地址 |
| `--music-interval` | `2.0` | 音乐轮询间隔（秒） |
| `--no-music` | 关闭 | 禁用音乐面板，只显示三栏状态 |
| `--control-url` | 由 `--url` 推导为 `/control` | 播放控制端点地址 |
| `--control-token` | 无 | 对应电脑端 `--control-token` |
| `--touch-device` | 自动查找 `axs_ts` | 指定触摸输入设备，如 `/dev/input/event2` |
| `--no-control` | 关闭 | 禁用触摸按钮与触摸监听 |
| `--interval` | `2.0` | 状态轮询间隔（秒） |
| `--fps` | `10.0` | 渲染帧率上限 |
| `--flip` | `h` | 屏幕方向：`none` / `h` / `v` / `hv` |
| `--keepawake` / `--no-keepawake` | 开启 | 防熄屏总开关 |
| `--keepawake-interval` | `0.5` | 防熄屏操作间隔（秒） |
| `--brightness` | `max` | 亮度策略，见下表 |

`deploy.sh` 的部署选项（`--url`、`--python`、`--app-dir`、`--no-start`）需写在应用参数之前，其余参数原样透传给 `pc_status_dash.py`。例如：

```bash
sh deploy.sh --url http://192.168.0.116:8765/status --fps 10 --brightness 50% --music-interval 2
```

**亮度策略 `--brightness`**

| 值 | 含义 |
| --- | --- |
| `max` / `full` | 拉到 `max_brightness`（默认） |
| `keep` / `none` / `off` | 完全不写亮度节点 |
| 整数（如 `120`） | 直接写原始值，自动 clamp 到上限 |
| 百分比（如 `50%`） | 按 `max_brightness` 的比例写入 |

### 触摸操作

词典笔端通过只读 `/dev/input/eventN`（自动查找 `axs_ts`，无需 evdev）接收触摸，在音乐面板底部显示五个图标按钮（对应 `Pen/icons/`）：

```
backward.fill  |  playpause.fill  |  forward.fill  |  speaker.1.fill  |  speaker.3.fill
```

- 图标为 LA 单色蒙版，按高亮 / 普通两态预染色并连同按钮底框预合成为小贴图，渲染时只做 5 次 paste，不逐帧绘制文字。
- 默认 `--flip h` 下触摸坐标与 560×170 逻辑画面 1:1 对应；按下即触发一次点击，拖动不会重复触发。
- 点击后由后台线程异步 `POST /control`（音量步进 5），对应按钮高亮约 1.5 秒，右下角显示 `OK` 或 `ERR`，不阻塞画面刷新。
- 暂停时仍保留音乐面板，方便直接点播放暂停图标继续；完全停止后回退三栏状态面板。
- 电脑端需启用 `/control`（默认开启；若设置了 `--control-token`，词典笔端需同步传 `--control-token`）；`--no-control` 可关闭触摸 UI 与监听。

---

## 辅助工具

- **音乐读取测试**（电脑端，独立脚本，不接入主服务）：

  ```bash
  python mac_now_playing_test.py --artwork /tmp/cover.jpg
  python mac_now_playing_test.py --json --repeat 3 --interval 2
  ```

- **词典笔截屏**（把 `/dev/fb0` 当前画面保存为 PNG）：

  ```bash
  python fbshot.py                          # 自动命名，存到 /data/screenshots/
  python fbshot.py --out /data/screenshots/a.png
  python fbshot.py --flip none              # 面板写入使用 --flip none 时
  ```

---

## 代码更新后的部署流程

1. 语法检查；
2. `bash pack.sh` 打包；
3. 把 `pen2pc_pen.tar.gz` 和 `deploy.sh` 推送到设备；
4. 在设备上执行 `sh deploy.sh --url http://<电脑IP>:8765/status`。

> PC 端服务由使用者自行重启，部署脚本不负责启停电脑端。
