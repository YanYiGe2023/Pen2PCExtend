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
        S --> M
    end
    subgraph PEN["词典笔端（Linux）"]
        PS["status.Poller<br/>轮询 /status"]
        PM["music.MusicPoller<br/>轮询 /music + /music/cover"]
        UI["dashboard / music_dash<br/>Pillow 渲染"]
        FB["fbdev.FB<br/>mmap → /dev/fb0"]
        PS --> UI
        PM --> UI
        UI --> FB
    end
    S -- "/status" --> PS
    S -- "/music" --> PM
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
│   ├── pc_status_server.py    # 主服务：/status、/music、/music/cover、/pen/config
│   ├── music_source.py        # 音乐读取逻辑（LX Music / nowplaying-api）
│   └── mac_now_playing_test.py# 独立测试脚本，不接入主服务
└── Pen/                       # 词典笔端
    ├── pc_status_dash.py      # 启动入口
    ├── fbshot.py              # 截屏工具：/dev/fb0 → PNG
    ├── fonts/                 # 自定义字体（递归自动搜索）
    │   └── Aa复古小猫画报集.ttf
    └── penapp/                # 词典笔端应用包
        ├── main.py            # 主循环与命令行参数
        ├── fbdev.py           # framebuffer 访问、防熄屏、亮度策略
        ├── rgb565.py          # RGB565 转换后端自动择优
        ├── imaging.py         # Pillow 工具、字体搜索与文本测量
        ├── dashboard.py       # 三栏状态面板渲染
        ├── status.py          # /status 后台轮询
        ├── music.py           # /music 与封面后台轮询、封面内存缓存
        └── music_dash.py      # 音乐面板渲染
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

---

## 音乐来源实现

统一入口是 `music_source.read_music(source=...)`，两个使用方（`pc_status_server.py` 与 `mac_now_playing_test.py`）复用同一份逻辑：

- **`auto` / `lx`**：请求 LX Music 开放 API `http://127.0.0.1:23330/status?filter=...`，封面取 `picUrl`（实测可靠）。服务不可用时，`auto` 自动回退到 `nowplaying-api`，`lx` 则返回错误。
- **`nowplaying-api`**：仅 macOS，需安装 `nowplaying-api`。首次读取约 22 秒（Swift 预热），之后约 1.4 秒；其 `artworkData` 实测常为空，因此封面仍以 LX Music 为准。
- **`none`**：不读取音乐。

封面下载按 URL 缓存（最多 4 张），避免每次轮询重复下载同一张图。

词典笔端的播放进度使用**设备本地接收时间**推进：`music_dash.render()` 用 `local_ts`（数据到达设备的本地时间）加上 `t - local_ts` 与播放速率的乘积，避免双机时钟不同步造成进度跳变。

---

## 渲染与显示

- **RGB565 转换**：`rgb565.get_converter()` 按性能从高到低探测后端——`PIL BGR;16`、`PIL-LUT`、`numpy`、`python-loop`，选中的后端会打印到 stderr。
- **屏幕方向**：`imaging.orient_transpose()` 对图像做转置以适配词典笔竖屏（默认 `--flip h`），截屏工具 `fbshot.py` 用逆变换还原为正常阅读方向。
- **上屏**：`fbdev.FB.show()` 通过 `mmap` 写入 `/dev/fb0`，把一帧平铺到多页显存，并用 `FBIOPAN_DISPLAY` 切换显示页。
- **字体**：`imaging.find_font_files()` 递归搜索 `Pen/fonts/` 与应用根目录，优先使用本地字体，其次系统候选字体，最后回退 Pillow 默认字体；选中字体只打印一次到 stderr。
- **渲染缓存**：中文字体的 FreeType 布局开销大，`music_dash._fit_text()` 缓存字符/字符串宽度避免逐字重复测量，`_scroll_strip()` 预渲染滚动标题条；`render()` 按所有显示内容（曲目、封面、进度条像素宽、时间、底部显示字符、滚动偏移）做键缓存整帧（最多 4 帧），绝大多数帧直接命中，仅在内容真正变化时重绘。
- **截屏工具**：`fbshot.py` 用 65536 项查找表把小端 RGB565 解码为 RGB，取双缓冲中的第一帧，默认存到 `/data/screenshots/`。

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
