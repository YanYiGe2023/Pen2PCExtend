# 技术实现

本文描述 Pen2PCExtend 的内部实现细节。项目简介、部署与使用说明见 [README.md](README.md)。

## 目标设备与适配

目标设备为**作业帮词典笔 S2 / S2 Pro**（Buildroot Linux 4.19 / armv7l，`/dev/fb0` 为 170×560 @16bpp，设备自带 `/opt/bin/python3`）。

换用其他词典笔或 Linux 设备时，通常需要稍作适配：

- **屏幕参数与方向**：`fbdev.read_geometry()` 通过 ioctl 读取分辨率 / bpp / 行跨度；若设备方向不同，用 `--flip` 调整。
- **RGB565 字节序**：`rgb565.get_converter()` 会自动探测后端，但需确认设备实际像素格式（本设备为小端 RGB565）。
- **防熄屏策略**：`fbdev.ensure_no_suspend()` 针对 S2/S2 Pro 原厂 `guliteos_test` 的休眠行为；其他设备的熄屏机制不同，可能需调整写入节点或改用其他保活方式。
- **Python 与依赖**：确认设备上的 Python 3 与 Pillow 可用；`deploy.sh` 默认的 `/opt/bin/python3` 可用 `--python` 覆盖。
- **字体**：把适配的中文字体放进 `Pen/fonts/` 即被自动加载。

---

## 工作原理

```mermaid
flowchart LR
    subgraph PC["电脑端（Windows / macOS）"]
        S["pc_status_server.py<br/>HTTP 服务 :8765"]
        M["music_source.py<br/>读取当前播放 + 封面"]
        C["control_source.py<br/>音量与播放控制"]
        S --> M
        S --> C
        C --> M
    end
    subgraph PEN["词典笔端（Linux）"]
        PS["status.Poller<br/>轮询 /status"]
        PM["music.MusicPoller<br/>轮询 /music + /music/cover"]
        TC["touch.TouchReader<br/>只读 /dev/input/eventN"]
        CT["control.Controller<br/>异步 POST /control"]
        UI["dashboard / music_dash<br/>Pillow 渲染 + 触摸按钮"]
        FB["fbdev.FB<br/>mmap → /dev/fb0"]
        PS --> UI
        PM --> UI
        TC --> UI
        UI --> CT
        UI --> FB
    end
    S -- "/status" --> PS
    S -- "/music" --> PM
    CT -- "/control" --> S
    C -. 控制后端 .-> S
    M -. 封面落盘 .-> S
```

- 电脑端用 `ThreadingHTTPServer` 同时提供状态与音乐接口；电池 / CPU / 内存由独立采样线程每秒更新，音乐由另一线程按间隔轮询。
- 词典笔端的状态轮询器（`status.Poller`）和音乐轮询器（`music.MusicPoller`）都运行在后台线程，主循环只读缓存快照，网络抖动不会阻塞渲染。
- 封面数据不塞进 JSON：`/music` 只返回封面元信息，图片二进制走 `/music/cover`；设备端按封面 `id` 判断是否变化，仅在新歌时重新下载并缓存在内存中。
- **封面点对点缩放**：Pen 连接成功后向 `POST /pen/config` 上报封面实际显示分辨率（`cover_size=126`）；PC 用与 Pen 端一致的算法（中心裁正方形 + LANCZOS）预先生成缩放版封面，`/music/cover` 直接下发，Pen 端渲染时直接贴图，省掉每帧缩放开销。PC 重启后 Pen 会在连接恢复时自动重报；Pillow 缺失或 Pen 未上报时回退原图。
- 主循环按 `--fps` 限帧渲染，播放中走音乐面板，否则走三栏状态面板。

---

## 目录结构

```
Pen2PCExtend/
├── README.md                  # 项目介绍与部署 / 使用
├── TECHNICAL.md               # 本文：技术实现
├── pack.sh                    # Mac 端打包脚本：只打包词典笔端
├── deploy.sh                  # 词典笔端部署脚本：解压 + 启动
├── PC/                        # 电脑端
│   ├── pc_status_server.py    # 主服务：/status、/music、/music/cover、/pen/config、/control
│   ├── music_source.py        # 音乐读取（默认 LX Music 优先；nowplaying-api 回退）
│   ├── control_source.py      # 默认 LX Music 优先，失败回退系统媒体控制
│   └── mac_now_playing_test.py# 独立测试脚本，不接入主服务
└── Pen/                       # 词典笔端
    ├── pc_status_dash.py      # 启动入口
    ├── fbshot.py              # 截屏工具：/dev/fb0 → PNG
    ├── fonts/                 # 自定义字体（递归自动搜索）
    │   └── Aa复古小猫画报集.ttf
    ├── icons/                 # 触摸按钮单色图标（LA PNG）
    └── penapp/                # 词典笔端应用包
        ├── main.py            # 主循环与命令行参数
        ├── fbdev.py           # framebuffer 访问、防熄屏、亮度策略
        ├── rgb565.py          # RGB565 转换后端自动择优
        ├── imaging.py         # Pillow 工具、字体搜索与文本测量
        ├── dashboard.py       # 三栏状态面板渲染
        ├── status.py          # /status 后台轮询
        ├── music.py           # /music 与封面后台轮询、封面内存缓存
        ├── music_dash.py      # 音乐面板渲染 + 触摸按钮布局/命中
        ├── touch.py           # 触摸屏事件读取（只读 /dev/input/eventN）
        └── control.py         # /control 异步 POST 客户端
```

---

## HTTP 接口

### `GET /status`

返回电池与性能数据，主要字段：

| 字段 | 说明 |
| --- | --- |
| `percent` | 电池百分比（`null` 表示无电池 / 不支持） |
| `plugged` / `charging` | 是否接电源 / 是否充电中 |
| `no_battery` / `low` / `critical` | 无电池 / 低电量 / 电量危急 |
| `seconds_left` | 预计剩余秒数（放电时） |
| `cpu_percent` | CPU 使用率（首次采样为 `null`） |
| `mem_percent` / `mem_used_gb` / `mem_total_gb` | 内存占用 |
| `platform` | `Windows` / `Darwin` / `Linux` |

采集方式：Windows 用 `GetSystemPowerStatus` / `GlobalMemoryStatusEx` / `GetSystemTimes`；macOS 用 `pmset` / `sysctl` + `vm_stat` / Mach `host_statistics`（失败时回退解析 `top`）；Linux 用 `/proc/stat` 计算 CPU。CPU 通过两次采样的差值计算，因此首次返回 `null`。

### `GET /music`

返回当前播放信息，主要字段：

| 字段 | 说明 |
| --- | --- |
| `playing` / `state` | 是否播放中 / `playing` / `paused` / `stoped` / `error` |
| `title` / `artist` / `album` | 曲目信息 |
| `duration` / `position` / `playback_rate` | 时长 / 进度 / 播放速率 |
| `source` / `app` | 数据来源（如 `lx-music`）/ 应用名 |
| `cover` | 封面元信息（含 `available`、`id`、`mime`、`width`、`height`、`bytes`、`url`） |
| `error` / `ts` | 错误信息 / 服务端时间戳 |

### `GET /music/cover`

返回封面图片二进制（`image/png` 或 `image/jpeg`），封面不可用时返回 404。服务端把封面按内容变化（ sha1 前 12 位）写入系统临时目录 `pen2pc_music/`，仅在内容变化时重写，再由该接口提供。若 Pen 已通过 `/pen/config` 上报封面分辨率且 Pillow 可用，则返回中心裁切 + LANCZOS 缩放后的点对点封面（PNG），`/music` 中 `cover.width`/`height`/`bytes`/`scaled` 也同步反映实际下发内容。

### `GET /pen/config` / `POST /pen/config`

Pen 上报自身配置，目前支持封面实际显示分辨率：

```json
{"cover_size": 126}
```

`POST` 返回 `{"ok": true, "cover_size": 126}`，`GET` 返回当前配置 `{"cover_size": 126}`（未上报时为 `null`）。配置变化或封面变化时 PC 自动重建缩放版；传 `{"cover_size": null}` 可恢复下发原图。

### `GET /control` / `POST /control`

执行音量与播放控制。`POST` 支持 JSON body、`application/x-www-form-urlencoded` body 或纯 URL query；`GET` 从 query 取参数。无 `action` 的 `GET` 返回 `actions`、`aliases`、`targets` 与当前 `volume`。

| 参数 | 说明 |
| --- | --- |
| `action` | 必填，见 `control_source.ACTIONS` / `ACTION_ALIASES`：`volume_up`、`volume_down`、`set_volume`、`mute`、`unmute`、`toggle_mute`、`play`、`pause`、`toggle`、`next`、`prev`、`seek` |
| `step` | 音量步进 1–100，默认 5 |
| `volume` | `set_volume` 的目标音量 0–100 |
| `mute` | 音量动作时顺带设置静音（布尔） |
| `offset` / `delta` | `seek` 的目标秒数；`delta=true` 时按当前进度相对跳转 |
| `target` | `auto`（默认，LX Music 优先、回退系统）/ `system`（仅系统媒体中心 + 系统音量）/ `player`（仅 LX Music） |
| `token` | 启用 `--control-token` 时校验，也可放 `X-Control-Token` 头 |

成功返回 `{"ok": true, "action", "backend", "detail", "volume", "music"}`，失败返回 `502` 并附错误详情；参数非法返回 `400`，令牌无效返回 `401`，禁用返回 `403`。控制成功后会立即刷新一次音乐快照（`_refresh_music_once`），无需等下一个轮询周期。

后端优先级（`control_source.apply`，默认 `target=auto`）：

- **音量（默认 `auto`）**：先改系统输出音量（macOS `osascript set volume`，Windows `SendKeys` 媒体键步进），失败再读 `/status?filter=status,volume,mute` 并下发 LX Music `/volume`、`/mute`；`target=player` 仅走 LX 播放器音量，`target=system` 仅走系统音量。
- **播放 / 暂停 / 上下曲（默认 `auto`）**：优先 LX Music 开放 API（`/play`、`/pause`、`/skip-next`、`/skip-prev`），`toggle` 先读 `/status` 判断状态；LX 不可用时回退 macOS `nowplaying-api` 的 `send_command`（MediaRemote，ctypes 直调、无 Swift 预热，支持 `play`/`pause`/`togglePlayPause`/`next`/`previous`，可绕开 AppleScript 自动化授权限制），再试 Music / Spotify AppleScript 或 Windows PowerShell 媒体键。`target=player` 仅走 LX Music，`target=system` 仅走系统媒体控制。
- **进度跳转（默认 `auto`）**：优先 LX `/seek`，不可用时用 `nowplaying-api.seek`；`delta=true` 需先读取当前进度（LX `/status` 或 `nowplaying-api.get_info`）。

---

## 音乐来源实现

统一入口是 `music_source.read_music(source=...)`，两个使用方（`pc_status_server.py` 与 `mac_now_playing_test.py`）复用同一份逻辑。默认 `auto`（LX Music 优先，封面稳定）：

- **`auto`（默认） / `lx`**：请求 LX Music 开放 API `http://127.0.0.1:23330/status?filter=...`，封面取 `picUrl`（实测稳定，而 macOS 媒体中心的 `artworkData` 对部分曲目为空）。服务不可用时 `auto` 回退到 `nowplaying-api`，`lx` 返回错误。LX 开放 API 同时提供 `volume`/`mute`，与 `/control` 默认目标一致。
- **`nowplaying`（可选）**：仅调用 `nowplaying-api.get_info()`，一次拿到标题 / 歌手 / 专辑 / 时长 / 进度 / 播放速率 / 封面（`artworkData`，部分曲目可用、部分为空）。首次读取约 22 秒（Swift 预热），之后约 1.4–1.6 秒；`pc_status_server.py` 用 `_music_read_lock` 串行化读取，避免 Swift 子进程重叠堆积。该库不提供音量接口，音量由 AppleScript 系统音量负责。
- **`none`**：不读取音乐。

封面下载按 URL 缓存（最多 4 张），避免每次轮询重复下载同一张图。

词典笔端的播放进度使用**设备本地接收时间**推进：`music_dash.render()` 仅在 `playing` 为真且 `playback_rate > 0` 时，用 `local_ts`（数据到达设备的本地时间）加上 `t - local_ts` 与播放速率的乘积，避免双机时钟不同步造成进度跳变；暂停时冻结进度条（LX Music 暂停后 `playbackRate` 仍可能为 1，故必须同时看 `playing`）。点击触摸按钮后 `Controller` 的 `on_done` 回调会触发 `MusicPoller.wake()` 立即重拉 `/music`，不必等下一个轮询周期。

---

## 渲染与显示

- **RGB565 转换**：`rgb565.get_converter()` 按性能从高到低探测后端——`PIL BGR;16`、`PIL-LUT`、`numpy`、`python-loop`，选中的后端会打印到 stderr。
- **屏幕方向**：`imaging.orient_transpose()` 对图像做转置以适配词典笔竖屏（默认 `--flip h`），截屏工具 `fbshot.py` 用逆变换还原为正常阅读方向。
- **上屏**：`fbdev.FB.show()` 通过 `mmap` 写入 `/dev/fb0`，把一帧平铺到多页显存，并用 `FBIOPAN_DISPLAY` 切换显示页。
- **字体**：`imaging.find_font_files()` 递归搜索 `Pen/fonts/` 与应用根目录，优先使用本地字体，其次系统候选字体，最后回退 Pillow 默认字体；选中字体只打印一次到 stderr。
- **渲染缓存**：中文字体的 FreeType 布局开销大，`music_dash._fit_text()` 缓存字符/字符串宽度避免逐字重复测量，`_scroll_strip()` 预渲染滚动标题条；`render()` 按所有显示内容（曲目、封面、进度条像素宽、时间、底部显示字符、滚动偏移）做键缓存整帧（最多 4 帧），绝大多数帧直接命中，仅在内容真正变化时重绘。
- **截屏工具**：`fbshot.py` 用 65536 项查找表把小端 RGB565 解码为 RGB，取双缓冲中的第一帧，默认存到 `/data/screenshots/`。

---

## 触摸控制 UI

参考 `PenTouchDemo/touch_demo.py` 与 `touch_reader.py` 在 axs15231 / axs_ts 上的实测结论，词典笔端加入了可点击的播放控制条：

- **输入读取**（`touch.py`）：从 `/proc/bus/input/devices` 按设备名评分找出 `axs_ts` 对应的 `/dev/input/eventN`，以 `O_RDONLY | O_NONBLOCK` 只读打开；arm32 的 `struct input_event` 为 16 字节 `<IIHHi`。主循环用 `select` 轮询（与帧率同频，无独立读设备线程），解析 `ABS_MT_POSITION_X(53)` / `Y(54)`，以 `BTN_TOUCH(330)` 与 `ABS_MT_TRACKING_ID(57)` 判定按下/抬起；每次按下只在 `EV_SYNC` 时产出一次 click，拖动不会重复触发。若设备节点打不开，只打印警告并继续显示面板。
- **坐标与布局**（`music_dash.py`、`imaging.load_icon`）：默认 `--flip h` 时触摸坐标与逻辑横屏 560×170 为 1:1。按钮条位于 `x=146..546, y=106..132`，5 个按钮宽 76、间距 5，对应 `prev` / `toggle` / `next` / `volume_down` / `volume_up`（音量 `step=5`）。图标资源放在 `Pen/icons/`（`backward.fill.png`、`playpause.fill.png`、`forward.fill.png`、`speaker.1.fill.png`、`speaker.3.fill.png`），为 255 白色 + alpha 蒙版的 LA PNG；`load_icon` 按高度 20px 等比 LANCZOS 缩放并按普通/高亮两态染成指定颜色，`_button_tile` 把底框与图标预合成为 76×27 的 RGB 小图并缓存（lru_cache），每帧只做 5 次 paste，不调用 FreeType 绘制按钮文字。主面板内容上移以腾出按钮条，底部 BAT/CPU/MEM 系统条保持不变。
- **指令发送**（`control.py`）：`Controller` 用单后台工作线程 + 有界队列（最多 8 条，满时丢弃最旧）串行 `POST /control`，不阻塞渲染；URL 由 `--url` 推导为 `/control`，可用 `--control-url` / `--control-token` 覆盖。点击后按钮高亮约 1.5 秒，系统条右下角显示 `OK` / `ERR` / `…`，帧缓存键包含高亮动作与反馈文本，状态变化才重绘。
- **面板切换**：有曲目且状态为 `playing` 或 `paused` 时显示带按钮的音乐面板（暂停时可直接点「播放」继续），`stoped` 或无曲目时仍回退三栏状态面板；`--no-control` 可同时关闭触摸监听与按钮。

---

## 打包与部署实现

- **`pack.sh`**（Mac）只打包 `Pen/` 目录到 `pen2pc_pen.tar.gz`，排除 `__pycache__`、`*.pyc`、`.DS_Store`、`__MACOSX`、`._*`、`*.tar.gz`，并设置 `COPYFILE_DISABLE=1` 避免 macOS 的 AppleDouble 元数据。`PC/pc_status_server.py` 不打入此包，需单独放到电脑端运行。
- **`deploy.sh`**（词典笔）保持 POSIX `sh` 兼容，是部署 / 启动 / 停止工具。首参为子命令（`deploy`、`install`、`start`、`stop`、`restart`、`status`、`help`），缺省为 `deploy`（兼容旧写法 `sh deploy.sh --url ...`）。它只解析开头的部署选项（`--url`、`--python`、`--app-dir`、`--no-start`），其余参数原样透传给 `pc_status_dash.py`；`--url` 会记录到 `.pc_status_dash.url`，`start`/`restart` 未指定时沿用上次地址。进程查询先从 `.pc_status_dash.pid` 读 PID 并用 `kill -0` 校验，失效时用 `ps` 兜底；停止时先 SIGTERM 再 SIGKILL，并用 `pkill` 清理残留。`deploy` 流程为：停止旧进程 → 解压覆盖 → `nohup` 后台启动 → 写 PID、URL 与日志。默认 Python 为 `/opt/bin/python3`，应用目录为脚本所在目录。

---

## 防熄屏机制

这是词典笔端最关键的兼容处理：

- 原厂主程序 `guliteos_test` 自带 15 秒熄屏与 3 分钟深度休眠（往 `/sys/power/state` 写 `mem` 挂起整机）；设备没有 `wake_lock` / `autosleep` 节点，只写 blank / 亮度挡不住深睡。
- 借鉴设备自带的 `penweb/server.py` 的 `wake_guard`，`fbdev.ensure_no_suspend()` 用 `mount --bind /tmp/no_suspend /sys/power/state` 把节点盖成内容为 `blocked` 的占位文件，原厂写 `mem` 因此落空。
- `keep_awake()` 每次调用都复查绑定，被 umount 后会自动重绑；同时把 `blank` 拉回 0 并按策略设置背光亮度。
- `release_no_suspend()` 只在**自己绑定过**时才解绑；正常退出（`finally`）会恢复原厂休眠行为。

> 若进程被 `kill -9` 或 SIGTERM 强杀，走不到 `finally`，bind mount 会残留到下次启动（新进程识别到 `blocked` 不会重复绑定）。需要恢复原厂行为时手动执行 `umount /sys/power/state`。

---

## 常见问题

- **面板显示 `OFFLINE`**：后台轮询失败，检查电脑 IP、端口与防火墙；词典笔 WiFi 掉线时也会出现，重连后自动恢复。
- **查看运行状态**：日志在词典笔端 `pc_status_dash.log`（`tail -f`），PID 在 `.pc_status_dash.pid`。
- **字体不生效**：确认字体文件为 `ttf/otf/ttc` 且位于 `Pen/fonts/` 下，避免以 `._` 开头的 AppleDouble 文件；启动日志会打印实际使用的字体路径。
