#!/usr/bin/env bash
# pathjump 幂等安装：装 user 服务 + 启用 linger（无需登录自启）
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
UNIT_DIR="$HOME/.config/systemd/user"
PORT="${PATHJUMP_PORT:-9097}"

echo "==> pathjump: $REPO"

command -v python3 >/dev/null || { echo "缺 python3"; exit 1; }
command -v cosmic-files >/dev/null || echo "!! 缺 cosmic-files：文件管理器打开会失败" >&2
command -v cosmic-term >/dev/null || echo "!! 缺 cosmic-term：终端打开会失败" >&2

chmod +x "$REPO/bin/pathjump"

# 端口占用检查（占用者是自己就放行，便于反复安装）
if ss -tlnH "sport = :$PORT" | grep -q .; then
  if ! systemctl --user is-active --quiet pathjump 2>/dev/null; then
    echo "!! 端口 $PORT 已被别的进程占用：" >&2
    ss -tlnp "sport = :$PORT" >&2
    exit 1
  fi
fi

mkdir -p "$UNIT_DIR"
install -m 644 "$REPO/systemd/pathjump.service" "$UNIT_DIR/pathjump.service"
systemctl --user daemon-reload
systemctl --user enable pathjump.service
systemctl --user restart pathjump.service

# 开机自启（不需要图形登录）
if ! loginctl show-user "$USER" -p Linger 2>/dev/null | grep -q 'Linger=yes'; then
  loginctl enable-linger "$USER" && echo "==> 已开启 linger"
fi

for _ in $(seq 1 20); do
  curl -fsS --noproxy '*' "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1 && break
  sleep 0.3
done

curl -fsS --noproxy '*' "http://127.0.0.1:$PORT/api/health" >/dev/null \
  || { echo "!! 服务没起来：journalctl --user -u pathjump -n 40 --no-pager" >&2; exit 1; }

echo "==> 已就绪：http://127.0.0.1:$PORT/"
