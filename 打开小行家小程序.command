#!/bin/zsh
# Finder launches .command files with a different working directory and PATH.
set -eu
cd "${0:A:h}"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
export TRUPIC_HOST=127.0.0.1 PORT=7341 TRUPIC_STAFF_PORT=0
export TRUPIC_DATA="$PWD/.trupic/mp-preview" TRUPIC_USAGE_MODE=demo
export TRUPIC_COOKIE_SECURE=0
base="http://127.0.0.1:$PORT"
preview="$base/#mp"

preview_ready() {
  curl --noproxy '*' -fs --max-time 2 "$base/" | grep -q '<title>小行家 Minipro' &&
    curl --noproxy '*' -fs --max-time 2 "$base/api/creative-skills" | grep -q '"launch"'
}

open_preview() {
  echo "小程序网页预览  $preview"
  if [[ "${1:-}" != --no-open ]]; then
    /usr/bin/open "$preview" || echo "请在浏览器中打开上方地址。"
  fi
}

if preview_ready; then
  echo "已检测到运行中的小行家，将使用该服务的工作空间。"
  open_preview "$@"
  exit 0
fi
if /usr/bin/nc -z -w 1 127.0.0.1 "$PORT" 2>/dev/null; then
  echo "端口 $PORT 已被占用，未启动新服务。请先检查本地服务。"
  exit 1
fi
if [[ ! -x .venv/bin/python ]]; then
  echo "缺少本地服务。请先在项目目录按 README 执行 npm ci 和 npm run setup。"
  exit 1
fi
if [[ ! -s dist/index.html ]] || [[ -n "$(find src public index.html vite.config.js -newer dist/index.html -print -quit)" ]]; then
  npm run build
fi

echo "正在启动本机演示工作空间，首次加载可能需要几秒。"
.venv/bin/python -m server.app &
server_pid=$!
trap 'kill "$server_pid" 2>/dev/null || true' EXIT
trap 'exit 0' INT TERM HUP
for i in {1..120}; do
  if ! kill -0 "$server_pid" 2>/dev/null; then
    echo "启动未完成，请检查上方服务日志。"
    exit 1
  fi
  if preview_ready; then
    open_preview "$@"
    echo "保持本窗口打开。按 Control + C 可停止预览。"
    wait "$server_pid"
    exit 0
  fi
  sleep 0.25
done
echo "服务未能就绪，请检查上方日志后重试。"
exit 1
