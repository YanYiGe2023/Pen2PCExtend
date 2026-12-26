# Pen2PCExtend

把电脑（Windows / macOS）的**实时状态**和**正在播放的音乐**投屏到**作业帮词典笔 S2 / S2 Pro** 的小屏幕上。

电脑端跑一个零依赖的 HTTP 服务，词典笔端轮询该服务并直接把内容画到 Linux framebuffer（`/dev/fb0`）上。两端通过局域网 HTTP 通信，词典笔端内置防熄屏策略，可长时间常驻显示。

## 功能概览

- **状态面板**：电池百分比与充电状态、CPU 使用率、内存占用（含已用 / 总量）。
- **音乐面板**：封面、标题 / 歌手 / 专辑与播放进度；播放中自动切换，停止后回退到状态面板。
- **音乐来源**：`LX Music` 开放 API 优先，可选 `nowplaying-api` 作为 macOS 回退。
- **防熄屏**：周期性刷新屏幕、设置背光，并阻止原厂深度休眠。
- **字体可替换**：把 `ttf/otf/ttc` 放进 `Pen/fonts/` 即被自动使用，无需改代码。

> 实现原理、目录结构、接口字段等见 [技术实现文档](TECHNICAL.md)。

## 运行效果

词典笔真机截图（560×170）：

**状态面板**（未播放音乐时）

![词典笔状态面板](screenshot.png)

**音乐面板**（播放中自动切换，含封面 / 曲目 / 进度；停止后回退到状态面板）

![词典笔音乐面板](screenshot-music.png)

---

## 环境要求

| 端 | 系统 | Python | 依赖 |
| --- | --- | --- | --- |
| 电脑端 | Windows / macOS | Python 3 | 无（标准库）；音乐回退路径可选 `nowplaying-api` |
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
| `--music-source` | `auto` | `auto` / `lx` / `nowplaying` / `none` |
| `--lx-url` | `http://127.0.0.1:23330` | LX Music 开放 API 地址 |
| `--music-interval` | `2.0` | 音乐轮询间隔（秒） |
| `--music-timeout` | `30.0` | `nowplaying-api` 回退读取超时（秒） |
| `--cover-dir` | 系统临时目录 `/pen2pc_music` | 封面临时目录 |

> 音乐来源需在 LX Music「设置 → 网络与开放 API」中启用（默认关闭）。

### 词典笔端 `pc_status_dash.py`

| 参数 | 默认值 | 说明 |
| --- | --- | --- |
| `--url` | `http://192.168.1.100:8765/status` | 状态接口地址 |
| `--music-url` | 由 `--url` 推导为 `/music` | 音乐接口地址 |
| `--music-interval` | `2.0` | 音乐轮询间隔（秒） |
| `--no-music` | 关闭 | 禁用音乐面板，只显示三栏状态 |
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
