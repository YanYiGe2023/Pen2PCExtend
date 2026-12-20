#!/bin/sh
# 词典笔端部署脚本：解压 pen2pc_pen.tar.gz 到脚本所在目录并启动状态/音乐面板
# 用法：
#   sh deploy.sh [--no-start] [--url URL] [--python PATH] [其他参数...]
# 示例：
#   sh deploy.sh --url http://192.168.1.23:8765/status --fps 10
#   sh deploy.sh --url http://192.168.1.23:8765/status --music-interval 2
set -e

SCRIPT_DIR=$(CDPATH= cd "$(dirname "$0")" && pwd)
cd "$SCRIPT_DIR" || exit 1

APP_DIR="$SCRIPT_DIR"
PYTHON="/opt/bin/python3"
TAR_NAME="pen2pc_pen.tar.gz"
TAR_PATH="$SCRIPT_DIR/$TAR_NAME"
PID_FILE="$APP_DIR/.pc_status_dash.pid"
LOG_FILE="$APP_DIR/pc_status_dash.log"
DEFAULT_URL="http://192.168.1.100:8765/status"

URL="$DEFAULT_URL"
NO_START=0

usage() {
    cat <<EOF
用法: sh $0 [选项] [其他参数...]
  --no-start        只解压，不启动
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
            shift 2
            ;;
        --url=*)
            URL="${1#*=}"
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

if [ ! -f "$TAR_PATH" ]; then
    echo "❌ 找不到 $TAR_PATH"
    echo "   请将 Mac 上生成的 $TAR_NAME 放到本脚本同目录"
    exit 1
fi

mkdir -p "$APP_DIR"

# 1. 停止旧进程，避免解压时文件被占用
if [ -f "$PID_FILE" ]; then
    OLD_PID=$(cat "$PID_FILE" 2>/dev/null || true)
    if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
        echo "🛑 停止旧进程 (PID: $OLD_PID)..."
        kill "$OLD_PID" 2>/dev/null || true
        sleep 1
        if kill -0 "$OLD_PID" 2>/dev/null; then
            kill -9 "$OLD_PID" 2>/dev/null || true
        fi
    fi
    rm -f "$PID_FILE"
fi

# 兜底：清理残留的状态面板进程（[p] 避免匹配到 pkill 自身）
pkill -f "[p]c_status_dash.py" 2>/dev/null || true

# 2. 解压覆盖
echo "📂 解压 $TAR_PATH 到 $APP_DIR..."
if ! tar -xzf "$TAR_PATH" -C "$APP_DIR"; then
    echo "❌ 解压失败"
    exit 1
fi
echo "✅ 解压完成"

if [ ! -f "$APP_DIR/pc_status_dash.py" ]; then
    echo "❌ 解压后找不到 $APP_DIR/pc_status_dash.py"
    exit 1
fi

if [ ! -d "$APP_DIR/penfb" ]; then
    echo "❌ 解压后找不到 $APP_DIR/penfb/"
    exit 1
fi

if [ "$NO_START" -eq 1 ]; then
    echo "⏸  已跳过启动 (--no-start)"
    echo "   手动前台运行: $PYTHON $APP_DIR/pc_status_dash.py --url $URL"
    exit 0
fi

# 3. 启动状态面板
echo "🚀 启动状态面板..."
nohup "$PYTHON" "$APP_DIR/pc_status_dash.py" --url "$URL" "$@" \
    > "$LOG_FILE" 2>&1 &
NEW_PID=$!
echo "$NEW_PID" > "$PID_FILE"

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
