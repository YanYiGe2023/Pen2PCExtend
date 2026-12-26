#!/bin/bash
# Mac 端打包脚本：只打包词典笔端需要的文件
set -e

cd "$(dirname "$0")"

TAR_NAME="pen2pc_pen.tar.gz"

if [ ! -f "Pen/pc_status_dash.py" ]; then
    echo "❌ 找不到 Pen/pc_status_dash.py"
    exit 1
fi

if [ ! -d "Pen/penapp" ]; then
    echo "❌ 找不到 Pen/penapp/ 目录"
    exit 1
fi

# 禁用 macOS 的 AppleDouble 元数据
export COPYFILE_DISABLE=1

echo "🧹 清理旧的压缩包..."
rm -f "$TAR_NAME"

echo "📦 打包词典笔端文件..."
tar --exclude="__pycache__" \
    --exclude="*.pyc" \
    --exclude=".DS_Store" \
    --exclude="__MACOSX" \
    --exclude="._*" \
    --exclude="*.tar.gz" \
    -czf "$TAR_NAME" -C Pen .

echo ""
echo "📂 压缩包内容:"
tar -tzf "$TAR_NAME"

echo ""
echo "✅ 打包完成: $(pwd)/$TAR_NAME"
ls -lh "$TAR_NAME"

echo ""
echo "提示: PC/pc_status_server.py 不打入此包，请单独放到 Windows 电脑上运行。"
