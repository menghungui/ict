#!/usr/bin/env bash
# 部署后收尾（2026-11-18）
# 跑完 deploy.sh 再跑这个：补 swap（1 核 1G 的保险）+ 自检缓存头、资源版本号、两个后端。
# 用法： bash after.sh
set -uo pipefail

echo "=== 1. swap（1 核 1G 防 OOM，漏了会出现随机 502）==="
if swapon --show 2>/dev/null | grep -q swapfile; then
  echo "已有 swapfile，跳过"
else
  if [ ! -f /swapfile ]; then
    fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null
  fi
  swapon /swapfile 2>/dev/null || true
  grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  echo "已创建 2G swapfile"
fi
free -h

echo
echo "=== 2. 缓存头（应出现 Cache-Control: no-cache）==="
if curl -sI http://127.0.0.1/chat.html | grep -i 'cache-control'; then
  :
else
  echo "!! 没有 Cache-Control：nginx 配置没换成新版（/opt/deploy.sh 是否是刚传的这份）"
fi

echo
echo "=== 3. 资源版本号（不能出现 __V__）==="
curl -s http://127.0.0.1/chat.html | grep -o 'app\.js?v=[0-9a-f]*' | head -1
if curl -s http://127.0.0.1/chat.html | grep -q '__V__'; then
  echo "!! 占位符没替换，包是旧 pack.sh 打的"
fi
echo -n "包版本标记： "; curl -s http://127.0.0.1/version.txt || echo "（没有 version.txt，包偏旧）"
echo -n "站内链接是否带版本号： "
curl -s http://127.0.0.1/chat.html | grep -c 'community\.html?v=' | sed 's/^0$/0 —— 没带，链接会命中手机旧缓存/'

echo
echo "=== 4. 两个后端 ==="
curl -s -m 5 http://127.0.0.1/healthz | head -c 320; echo
curl -s -m 5 http://127.0.0.1:8011/api/v2/health | head -c 320; echo
