#!/bin/sh
# 词典笔端部署 / 启动 / 停止工具（POSIX sh 兼容）
# 用法：
#   sh deploy.sh [子命令] [选项] [其他参数...]
# 示例：
#   sh deploy.sh deploy --url http://192.168.0.116:8765/status   # 解压并启动（默认子命令）
#   sh deploy.sh --url http://192.168.0.116:8765/status          # 同上，兼容旧写法
#   sh deploy.sh install                                         # 只解压，不启动
#   sh deploy.sh start                                           # 只启动（沿用上次 URL）
#   sh deploy.sh stop                                            # 只停止
#   sh deploy.sh restart --fps 5                                 # 重启并追加应用参数
#   sh deploy.sh status                                          # 查看运行状态
set -e

SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)
cd "$SCRIPT_DIR" || exit 1

APP_DIR="$SCRIPT_DIR"
PYTHON="/opt/bin/python3"
TAR_NAME="pen2pc_pen.tar.gz"
TAR_PATH="$SCRIPT_DIR/$TAR_NAME"
DEFAULT_URL="http://192.168.1.100:8765/status"

URL="$DEFAULT_URL"
URL_SET=0
NO_START=0
CMD="deploy"

usage() {
    cat <<EOF
用法: sh $0 [子命令] [选项] [其他参数...]

子命令 (默认: deploy):
  deploy            停止旧进程 → 解压新包 → 启动（兼容旧写法：直接写选项）
  install           只停止并解压，不启动（等价于 deploy --no-start）
  start             启动面板，不解压；未指定 --url 时沿用上次记录
  stop              停止面板，不删文件
  restart           停止并重新启动，不解压
  status            查看面板运行状态
  help              显示本帮助

部署选项:
  --no-start        deploy 时只解压，不启动
  --url URL         电脑端状态接口地址（默认: $DEFAULT_URL）
  --python PATH     Python 解释器路径（默认: $PYTHON）
  --app-dir DIR     安装目录（默认: 脚本所在目录）
  --                 后续参数全部透传给 pc_status_dash.py
  --help            显示本帮助

说明: 部署选项需写在应用参数之前；其余参数原样传给 pc_status_dash.py，
      如 --fps 10 --flip none --brightness 50% --brightness keep --keepawake-interval 5
      音乐面板：默认由 --url 推导 /music 端点，可用 --music-url 指定，
      --no-music 禁用；放音乐时显示曲目+封面，否则显示电池/CPU/内存。
EOF
}

# 首参是子命令则取出；否则保持默认 deploy（向后兼容旧调用）
case "$1" in
    deploy|install|start|stop|restart|status)
        CMD="$1"
        shift
        ;;
    -h|--help|help)
        usage
        exit 0
        ;;
esac

# POSIX sh 兼容：只解析开头的部署选项，剩余 "$@" 原样透传
while [ $# -gt 0 ]; do
    case "$1" in
        --no-start)
            NO_START=1
            shift
            ;;
        --url)
            if [ $# -lt 2 ]; then
                echo "❌ --url 缺少参数"
                usage
                exit 1
            fi
            URL="$2"
            URL_SET=1
            shift 2
            ;;
        --url=*)
            URL="${1#*=}"
            URL_SET=1
            shift
            ;;
        --python)
            if [ $# -lt 2 ]; then
                echo "❌ --python 缺少参数"
                usage
                exit 1
            fi
            PYTHON="$2"
            shift 2
            ;;
        --python=*)
            PYTHON="${1#*=}"
            shift
            ;;
        --app-dir)
            if [ $# -lt 2 ]; then
                echo "❌ --app-dir 缺少参数"
                usage
                exit 1
            fi
            APP_DIR="$2"
            shift 2
            ;;
        --app-dir=*)
            APP_DIR="${1#*=}"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        --)
            shift
            break
            ;;
        *)
            break
            ;;
    esac
done

PID_FILE="$APP_DIR/.pc_status_dash.pid"
LOG_FILE="$APP_DIR/pc_status_dash.log"
URL_FILE="$APP_DIR/.pc_status_dash.url"

# 从 PID 文件读取，失效时用 ps 兜底查找；返回 0 并输出 PID，否则返回 1
read_pid() {
    P=""
    if [ -f "$PID_FILE" ]; then
        P=$(tr -d ' \n\r' < "$PID_FILE" 2>/dev/null) || P=""
        if [ -n "$P" ] && kill -0 "$P" 2>/dev/null; then
            printf '%s\n' "$P"
            return 0
        fi
    fi
    P=$(ps 2>/dev/null | grep "[p]c_status_dash.py" | awk '{print $1}' | head -1) || P=""
    if [ -n "$P" ] && kill -0 "$P" 2>/dev/null; then
        printf '%s\n' "$P"
        return 0
    fi
    return 1
}

CMD_LINE() {
    ps 2>/dev/null | grep "[p]c_status_dash.py" | head -1 || true
}

do_stop() {
    P=$(read_pid) || P=""
    if [ -n "$P" ]; then
        echo "🛑 停止面板 (PID: $P)..."
        kill "$P" 2>/dev/null || true
        sleep 1
        if kill -0 "$P" 2>/dev/null; then
            kill -9 "$P" 2>/dev/null || true
            sleep 0.3
        fi
    fi
    # 兜底：清理残留的状态面板进程（[p] 避免匹配到 pkill 自身）
    pkill -f "[p]c_status_dash.py" 2>/dev/null || true
    rm -f "$PID_FILE"
    echo "✅ 已停止"
}

check_files() {
    if [ ! -f "$APP_DIR/pc_status_dash.py" ]; then
        echo "❌ 找不到 $APP_DIR/pc_status_dash.py"
        exit 1
    fi
    if [ ! -d "$APP_DIR/penapp" ]; then
        echo "❌ 找不到 $APP_DIR/penapp/"
        exit 1
    fi
}

do_install() {
    if [ ! -f "$TAR_PATH" ]; then
        echo "❌ 找不到 $TAR_PATH"
        echo "   请将 Mac 上生成的 $TAR_NAME 放到本脚本同目录"
        exit 1
    fi
    mkdir -p "$APP_DIR"
    echo "📂 解压 $TAR_PATH 到 $APP_DIR..."
    if ! tar -xzf "$TAR_PATH" -C "$APP_DIR"; then
        echo "❌ 解压失败"
        exit 1
    fi
    echo "✅ 解压完成"
    check_files
}

do_start() {
    check_files
    P=$(read_pid) || P=""
    if [ -n "$P" ]; then
        echo "ℹ️  面板已在运行 (PID: $P)，如需重启请用 restart"
        exit 0
    fi
    # 未显式指定 --url 时沿用上次启动记录
    if [ "$URL_SET" -eq 0 ] && [ -f "$URL_FILE" ]; then
        SAVED_URL=$(tr -d ' \n\r' < "$URL_FILE" 2>/dev/null) || SAVED_URL=""
        if [ -n "$SAVED_URL" ]; then
            URL="$SAVED_URL"
        fi
    fi
    echo "🚀 启动状态面板..."
    nohup "$PYTHON" "$APP_DIR/pc_status_dash.py" --url "$URL" "$@" \
        > "$LOG_FILE" 2>&1 &
    NEW_PID=$!
    echo "$NEW_PID" > "$PID_FILE"
    printf '%s\n' "$URL" > "$URL_FILE"

    sleep 1
    if kill -0 "$NEW_PID" 2>/dev/null; then
        echo "✅ 启动成功 (PID: $NEW_PID)"
        echo "   状态接口: $URL"
        echo "   日志: $LOG_FILE"
    else
        echo "❌ 启动失败，请查看日志:"
        cat "$LOG_FILE"
        exit 1
    fi
}

do_status() {
    P=$(read_pid) || P=""
    if [ -n "$P" ]; then
        echo "✅ 运行中 (PID: $P)"
        if [ -f "$URL_FILE" ]; then
            echo "   状态接口: $(cat "$URL_FILE")"
        fi
        echo "   日志: $LOG_FILE"
        CMD_LINE
    else
        echo "⏹  未运行"
        if [ -f "$PID_FILE" ]; then
            echo "   (残留 PID 文件已忽略)"
        fi
    fi
}

case "$CMD" in
    deploy)
        do_stop
        do_install
        if [ "$NO_START" -eq 1 ]; then
            echo "⏸  已跳过启动 (--no-start)"
            echo "   手动前台运行: $PYTHON $APP_DIR/pc_status_dash.py --url $URL"
            exit 0
        fi
        do_start "$@"
        ;;
    install)
        do_stop
        do_install
        ;;
    start)
        do_start "$@"
        ;;
    stop)
        do_stop
        ;;
    restart)
        do_stop
        do_start "$@"
        ;;
    status)
        do_status
        ;;
esac
