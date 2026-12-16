#!/usr/bin/env bash
# 银龄智声 · 服务器端一键部署
# 适用：华为云 ECS，镜像 Ubuntu 22.04 / Debian 12（openEuler、CentOS 不要用这个脚本）
# 用法：sudo bash deploy.sh /opt/ylzs-pkg.tar.gz
#
# 做四件事：装依赖 → 解包 → 建 venv 装 pip 包 → 写 systemd + nginx 并拉起
# 只改这几处：/opt/ylzs、/var/www/ylzs、/etc/systemd/system/ylzs.service、
#             /etc/nginx/sites-available/ylzs

set -euo pipefail

PKG="${1:-/opt/ylzs-pkg.tar.gz}"
APP=/opt/ylzs
WEB=/var/www/ylzs/web
UNIT=/etc/systemd/system/ylzs.service
UNIT_V2=/etc/systemd/system/ylzs-v2.service
NGX=/etc/nginx/sites-available/ylzs
PIPMIRROR=https://mirrors.huaweicloud.com/repository/pypi/simple/

# https.sh 在哪里：2026-12-11 起两个脚本一起打进包，解包后落在 /opt/ylzs/deploy/，
# 而老部署留在 /opt/。先找同目录、再退 /opt，两处都能跑。
# 为什么不能继续写死：写死的 /opt/https.sh 在新位置不存在，而它包在 if 里 →
# 静默跳过 https 配置，手机打不开 https，日志却一路显示成功。
SELF_DIR="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
HTTPS_SH=""
for _cand in "$SELF_DIR/https.sh" /opt/https.sh; do
  if [[ -f "$_cand" ]]; then HTTPS_SH="$_cand"; break; fi
done

log() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
die() { printf '\n\033[1;31m!!  %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "要用 root 跑： sudo bash deploy.sh $PKG"
[[ -f "$PKG" ]] || die "找不到安装包 $PKG"

# ── 包自检（2026-12-08 加）──────────────────────────────────────
# 原来只判「文件在不在」，不判「是不是这次要传的那个包」。
# scp 没传成时 /opt/ylzs-pkg.tar.gz 还是上一个包，tar 解出来的就是旧内容，
# 脚本照样把 8 步跑完、照样打印「前端 22 个页面已就位」——全程一个错都不报。
# 线上表现是「部署跑了但页面没变」，只能靠人事后 curl 版本号才发现（12-08 真发生过）。
PKGSIZE=$(stat -c%s "$PKG")
PKGVER=$(tar -xzOf "$PKG" web/version.txt 2>/dev/null | head -1 | awk '{print $1}' || true)
if [[ -z "${PKGVER:-}" ]]; then
  die "包里读不到 web/version.txt —— 包不完整（多半只传了一半），当前 $PKGSIZE 字节"
fi
log "0/8 包自检：${PKGSIZE} 字节，包内版本 ${PKGVER}"

# 比线上还旧就直接停（2026-12-14 加）。
# 上面那段只判「包能不能读」，判不出「这是不是这次要传的那个」：
# 今天真发生了 —— scp 没落地，/opt 里还是上一版（879655 字节 / 886cc265），
# 脚本照样 8 步跑完、照样打「前端都已就位」，装完版本一点没变。
# version.txt 第二列是打包时刻（2026-12-14T05:31:18Z），字符串比大小就够用，
# 不需要 date 解析 —— 少一个能出错的地方。
PKGTS=$(tar -xzOf "$PKG" web/version.txt 2>/dev/null | head -1 | awk '{print $2}' || true)
CURVER=$(awk 'NR==1{print $1}' "$WEB/version.txt" 2>/dev/null || true)
CURTS=$(awk 'NR==1{print $2}' "$WEB/version.txt" 2>/dev/null || true)
if [[ -n "${CURTS:-}" && -n "${PKGTS:-}" && "$PKGTS" < "$CURTS" ]]; then
  die "这个包比线上还旧，停下不装：包内 ${PKGVER}（${PKGTS}）/ 线上 ${CURVER}（${CURTS}）。
      多半是 scp 没传成，/opt 里还是上一个包。回本机重传，先在服务器上看 ls -l 的字节数对不对，再跑这一步。"
fi

log "1/8 装系统依赖"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq python3 python3-venv python3-pip nginx curl tar >/dev/null
command -v nginx >/dev/null || die "nginx 没装上，检查 apt 源"
python3 -c 'import sys; assert sys.version_info >= (3,9), sys.version' \
  || die "python 低于 3.9，换 Ubuntu 22.04 镜像"

log "2/8 解包"
mkdir -p "$APP" "$WEB"
# 服务器上已有的 .env 要留住。包里也带了一份，直接解包会把它覆盖回
# 打那一刻的密码/密钥；DCS 密码、MaaS Key 一旦对不上，线上表现是
# 「session_store 变回 memory」「模型一句都调不通」，而且不报错。
ENVKEEP=""
if [[ -f "$APP/backend/.env" ]]; then
  ENVKEEP="$(mktemp)"
  cp -a "$APP/backend/.env" "$ENVKEEP"
fi
tar xzf "$PKG" -C "$APP"
if [[ -n "$ENVKEEP" ]]; then
  cp -a "$ENVKEEP" "$APP/backend/.env"
  rm -f "$ENVKEEP"
fi
[[ -f "$APP/backend/main.py" ]] || die "包里没有 backend/main.py —— 打包目录结构不对"
[[ -f "$APP/web/index.html" ]] || die "包里没有 web/index.html —— 打包目录结构不对"
[[ -f "$APP/v2api/main.py" ]] || die "包里没有 v2api/main.py —— 新版薄后端没打进去"
mkdir -p "$APP/v2api/data"
rm -rf "${WEB:?}"/*
cp -a "$APP/web/." "$WEB/"
# cp 之后立刻核对 nginx 真正读的那个目录 —— 这一步能抓出「解包了但没拷过去」。
# 回滚（故意部署旧包）不会误伤：那时包内版本与目标目录版本本来就一致。
WEBVER=$(cat "$WEB/version.txt" 2>/dev/null | awk '{print $1}' || true)
if [[ "${WEBVER:-}" != "$PKGVER" ]]; then
  die "版本对不上：包是 ${PKGVER}，/var/www/ylzs/web 是 ${WEBVER:-空} —— 拷贝或权限有问题"
fi
log "        版本已核对：/opt/ylzs 与 /var/www 都是 ${PKGVER}"
WEBFILES=$(find "$WEB" -name '*.html' | wc -l)
echo "    前端 $WEBFILES 个页面已就位"

# .env 里有 MaaS 的 API Key，别让同机其他账号读得到
if [[ -f "$APP/backend/.env" ]]; then
  chmod 600 "$APP/backend/.env"
  if [[ -n "$ENVKEEP" ]]; then
    echo "    .env 沿用服务器上原来那份（权限 600）"
  else
    echo "    .env 已就位（权限 600）"
  fi
else
  echo "    警告：包里没有 backend/.env —— 后端会走纯规则兜底，模型一句都调不通"
fi

log "3/8 虚拟环境 + 依赖（走华为云内网镜像）"
if [[ ! -x "$APP/venv/bin/python" ]]; then
  python3 -m venv "$APP/venv"
fi
"$APP/venv/bin/pip" install -q -U pip -i "$PIPMIRROR" >/dev/null
# 依赖装不全不让整个部署挂掉：社区数据会退回本地文件，产品照跑。
"$APP/venv/bin/pip" install -q -r "$APP/backend/requirements.txt" -i "$PIPMIRROR" >/dev/null \
  || echo "！依赖没装全（pymysql/cryptography 缺了的话社区会退回本地文件）"
# v2 自己那份（2026-11-24）：图片认字要的 OCR SDK。
# 单独一份是因为主线的 requirements.txt 不能动 —— 那份是队友的后端。
# 装不上只影响「认图」，不影响对话和社区，所以不让它中断部署。
if [[ -f "$APP/v2api/requirements.txt" ]]; then
  "$APP/venv/bin/pip" install -q -r "$APP/v2api/requirements.txt" -i "$PIPMIRROR" >/dev/null \
    || echo "！图片认字的 SDK 没装上（huaweicloudsdkocr），发图会回「这个版本还认不了图」"
fi
"$APP/venv/bin/python" -c 'import fastapi, uvicorn; print("    fastapi", fastapi.__version__)'
"$APP/venv/bin/python" -c 'import huaweicloudsdkocr; print("    图片认字 SDK：已装")' 2>/dev/null \
  || echo "    图片认字 SDK：没装（不影响对话）"

log "4/8 systemd 主线"
cat > "$UNIT" <<'UNITEOF'
[Unit]
Description=Yinling Zhisheng backend (H5 + algo)
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/ylzs/backend
Environment=PYTHONUNBUFFERED=1
Environment=TZ=Asia/Shanghai
# workers 必须是 1。会话存在进程内存里（_SESSIONS / _HISTORY），
# 多 worker 会各存各的，表现是「上一句它记不住」，而且只偶发。
ExecStart=/opt/ylzs/venv/bin/uvicorn main:app --host 127.0.0.1 --port 8010 --workers 1 --proxy-headers
Restart=always
RestartSec=3
StandardOutput=append:/var/log/ylzs.log
StandardError=append:/var/log/ylzs.log

[Install]
WantedBy=multi-user.target
UNITEOF

systemctl daemon-reload
systemctl enable ylzs >/dev/null 2>&1 || true
systemctl restart ylzs

log "5/8 systemd（v2 薄后端 8011）"
# 为什么要有第二个进程：
#   主线 8010 是队友的后端，一个字都不动；但新版九页需要真数据（浏览/顶/发帖/举报），
#   还要一层急症前哨（「吐血了」不能让主线回「您说，我听着呢。」）。
#   这两件事写在 v2api/ 里，独立进程、独立数据文件，主线挂了它也不影响。
cat > "$UNIT_V2" <<'UNITV2EOF'
[Unit]
Description=Yinling Zhisheng v2 thin backend (community data + emergency guard)
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/ylzs/v2api
Environment=PYTHONUNBUFFERED=1
Environment=TZ=Asia/Shanghai
Environment=YLZS_ALGO=/opt/ylzs/backend/algo
# worker 数保持 1，别动。会话虽然已外置到 Redis，但社区数据还是
# v2api/data/v2store.json，用的是进程内锁——开多 worker 会写冲突、丢帖。
# 要放开这个限制得先把 store.py 换成 RDS，那是另一件事。
ExecStart=/opt/ylzs/venv/bin/uvicorn main:app --host 127.0.0.1 --port 8011 --workers 1 --proxy-headers
Restart=always
RestartSec=3
StandardOutput=append:/var/log/ylzs-v2.log
StandardError=append:/var/log/ylzs-v2.log

[Install]
WantedBy=multi-user.target
UNITV2EOF

systemctl daemon-reload
systemctl enable ylzs-v2 >/dev/null 2>&1 || true
systemctl restart ylzs-v2

log "6/8 nginx"
# 域名 + 证书都在的时候，站点配置交给 https.sh 生成（80 保 IP 直连 + 443/8443 给手机）。
# 没有域名就走原来的纯 80 配置。两条路都能独立跑通，不会因为 https 没配好而部署失败。
if [[ -f /etc/ylzs-domain && -n "$HTTPS_SH" ]]; then
  bash "$HTTPS_SH" "$(cat /etc/ylzs-domain)" config-only \
    || echo "    https 配置生成失败，退回纯 80 配置（http 照常能用）"
fi
if grep -q 'ssl_certificate' "$NGX" 2>/dev/null; then
  echo "    已按 https 配置生成（域名 $(cat /etc/ylzs-domain 2>/dev/null)）"
else
  cat > "$NGX" <<'NGXEOF'

server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;

    root /var/www/ylzs/web;
    index index.html;
    charset utf-8;
    client_max_body_size 10m;

    # 压缩。和 /etc/nginx/snippets/ylzs-common.conf 里那份是同一件事，
    # 但这里是「没有域名／没有证书」时的独立 fallback 配置，不引用 snippets，
    # 所以只能各写一份。改一处记得改另一处（两处都在 deploy 目录里，grep gzip 能找到）。
    # 起因：/api/v2/facts 返回 51 KB，ECS 出口实测 66 KB/s，打开手册页要 0.8 秒。
    gzip            on;
    gzip_vary       on;
    gzip_comp_level 5;
    gzip_min_length 1024;
    gzip_types      application/json application/javascript
                    text/css text/plain text/xml application/xml image/svg+xml;

    # v2 薄后端（新版九页的数据 + 急症前哨）。
    # ^~ 保证 /api/v2/ 不会被下面的 /api/ 抢走——nginx 前缀匹配取最长，
    # 但加了 ^~ 之后连正则都不再试，避免以后谁加一条正则把它顶掉。
    location ^~ /api/v2/ {
        proxy_pass http://127.0.0.1:8011;
        proxy_http_version 1.1;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }

    # 主线后端接口。proxy_pass 不带路径，原样转发 /api/xxx
    location /api/ {
        proxy_pass http://127.0.0.1:8010;
        proxy_http_version 1.1;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }

    # 后端自带的东西：存活检查、接口文档、六个办事演示页
    location = /healthz      { proxy_pass http://127.0.0.1:8010; }
    location = /openapi.json { proxy_pass http://127.0.0.1:8010; }
    location /docs           { proxy_pass http://127.0.0.1:8010; }
    location /static/        { proxy_pass http://127.0.0.1:8010; }

    # 缓存策略（2026-11-18 补）。
    # 原来一条 Cache-Control 都没发，只靠 ETag / Last-Modified。nginx 的默认行为是
    # 「不明确禁止就允许启发式缓存」，手机浏览器（微信 X5 尤其激进）会把 HTML 和
    # app.js 缓存很久，且不一定回源校验 —— 现象是服务器上文件明明换了，
    # 手机上还是旧页面，重启服务、重新部署多少次都没用，很容易误判成部署失败。
    # 现在：HTML 不强缓存；静态资源要求每次校验（命中 ETag 回 304，只有几十字节）。
    location / {
        try_files $uri $uri/ =404;
        add_header Cache-Control "no-cache, must-revalidate" always;
    }

    location /assets/ {
        add_header Cache-Control "no-cache, must-revalidate" always;
    }
}
NGXEOF
    rm -f /etc/nginx/sites-enabled/default
    ln -sfn "$NGX" /etc/nginx/sites-enabled/ylzs
    nginx -t >/dev/null 2>&1 || { nginx -t; die "nginx 配置有错，看上面"; }
    systemctl restart nginx
  echo "    已按纯 http 配置生成（没有域名或没有证书）"
fi

# 注：8443 的配置不在这里补回。它在上面 6/8 那段开头就已经处理了（有 /etc/ylzs-domain
# 且找得到 https.sh（同目录优先，退 /opt），就先让 https.sh 生成完整配置，
# 再用 grep ssl_certificate 判断是否要走下面这个纯 80 的 fallback）。
# 2026-12-01 曾在这里重复写过一遍，是看漏了 —— 已删。

log "7/8 等后端起来"
OK=0
for i in $(seq 1 30); do
  if curl -fsS --max-time 2 http://127.0.0.1:8010/healthz >/dev/null 2>&1; then OK=1; break; fi
  sleep 1
done
if [[ $OK -ne 1 ]]; then
  echo "---- journalctl 最后 40 行 ----"
  journalctl -u ylzs -n 40 --no-pager || true
  echo "---- /var/log/ylzs.log 最后 20 行 ----"
  tail -20 /var/log/ylzs.log 2>/dev/null || true
  die "后端 30 秒没起来"
fi

V2OK=0
for i in $(seq 1 20); do
  if curl -fsS --max-time 2 http://127.0.0.1:8011/api/v2/health >/dev/null 2>&1; then V2OK=1; break; fi
  sleep 1
done
if [[ $V2OK -ne 1 ]]; then
  echo "---- v2 后端日志最后 30 行（不致命，前端会自动退回主线接口）----"
  tail -30 /var/log/ylzs-v2.log 2>/dev/null || true
fi

log "8/8 自检"
curl -fsS --max-time 3 http://127.0.0.1/healthz >/dev/null && echo "    nginx → 主线后端：通"
if [[ $V2OK -eq 1 ]]; then echo "    nginx → v2 后端：通"; fi
curl -fsS --max-time 3 http://127.0.0.1/ >/dev/null       && echo "    首页静态：通"

# 语音识别自检（2026-11-21 加）：送一段 1 秒静音，只判断「通不通」，不看识别出什么。
# 为什么必须单独验：SIS 的失败和成功在界面上长得一样 —— 老人按一下话筒，
#   失败也只是「没听清」。而这里最容易踩的坑是华为云内网限制（ECS 和 SIS 同区，
#   VPC 的 DNS 把 sis-ext.* 解析成内网地址，APIG 直接 401 要求走 VPC 终端节点）。
#   静音送进去，只要不是 401 inner network，就说明网络和鉴权这层已经通了。
if [[ $V2OK -eq 1 ]] && [[ -x "$APP/venv/bin/python" ]]; then
  echo "    语音识别："
  "$APP/venv/bin/python" - <<'PYEOF' || true
import base64, io, json, sys, urllib.error, urllib.request, wave
sr = 16000
buf = io.BytesIO()
w = wave.open(buf, "wb")
w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
w.writeframes(b"\x00\x00" * sr)
w.close()
b64 = base64.b64encode(buf.getvalue()).decode()
req = urllib.request.Request(
    "http://127.0.0.1:8011/api/v2/asr",
    # dialect=auto：会先打普通话，认出不到 4 个字再并行试四川话/粤语/上海话。
    # 静音时四个模型都听不出东西，跑完要 5-8 秒，然后回 502「没听清」——这是对的。
    data=json.dumps({"audio": b64, "fmt": "wav", "dialect": "auto"}).encode(),
    headers={"Content-Type": "application/json"})
try:
    r = urllib.request.urlopen(req, timeout=40)
    print("      返回", r.status, r.read().decode()[:200])
except urllib.error.HTTPError as e:
    body = e.read().decode()[:400]
    print("      返回", e.code, body)
    if "inner network" in body:
        sys.stdout.write("      \033[1;31m内网限制还在，把这行发给队长\033[0m\n")
    elif ("没听清" in body) or ("识别结果为空" in body) or ("空" in body):
        sys.stdout.write("      \033[1;32m网络与鉴权已通，自动方言四个模型都跑完了（静音没字，正常）\033[0m\n")
except Exception as e:
    print("      调用失败：", type(e).__name__, e)
PYEOF
  echo "    语音识别状态："
  curl -s --max-time 3 http://127.0.0.1:8011/api/v2/health \
    | "$APP/venv/bin/python" -c 'import json,sys; d=json.load(sys.stdin).get("asr",{}); print("      net =", d.get("net"), "| dns =", d.get("dns"), "| backend =", d.get("backend"))' 2>/dev/null || true
fi
# 取公网 IP。ifconfig.me / ipify 都取不到时退到华为云元数据服务，
# 全都失败就只打内网地址并明确标注——否则有人会照着 192.168.x.x
# 在手机上打开，必然打不开，还以为是部署坏了。
PUB_IP=$(curl -s --max-time 4 https://ifconfig.me 2>/dev/null || true)
[[ -z "$PUB_IP" ]] && PUB_IP=$(curl -s --max-time 4 https://api.ipify.org 2>/dev/null || true)
[[ -z "$PUB_IP" ]] && PUB_IP=$(curl -s --max-time 3 http://169.254.169.254/latest/meta-data/public-ipv4 2>/dev/null || true)
PUB_IP=$(printf '%s' "$PUB_IP" | tr -d '[:space:]')
IN_IP=$(hostname -I 2>/dev/null | awk '{print $1}' || true)

if [[ -n "$PUB_IP" ]]; then
  printf '\n\033[1;32m部署完成。手机浏览器打开： http://%s/\033[0m\n\n' "$PUB_IP"
else
  printf '\n\033[1;32m部署完成。\033[0m\n'
  printf '  内网地址（仅同局域网可访问）： http://%s/\n' "$IN_IP"
  printf '  \033[1;33m手机请用控制台里的「弹性公网 IP」访问，不要用上面这个内网地址。\033[0m\n\n'
fi
printf '把下面两段发给我，我来核对：\n\n'
echo '--- /healthz ---'
curl -s --max-time 3 http://127.0.0.1/healthz | head -c 600
echo
echo '--- /api/v2/health ---'
curl -s --max-time 3 http://127.0.0.1:8011/api/v2/health | head -c 400
echo
echo '--- /api/v2/chat 试两句：一句普通症状、一句急症 ---'
curl -s --max-time 20 -X POST http://127.0.0.1:8011/api/v2/chat \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"deploy-check","text":"我头晕"}' | head -c 400
echo
curl -s --max-time 20 -X POST http://127.0.0.1:8011/api/v2/chat \
  -H 'Content-Type: application/json' \
  -d '{"session_id":"deploy-check2","text":"吐血了"}' | head -c 400
echo
echo '--- /api/v2/feed 第一栏几条 ---'
curl -s --max-time 5 'http://127.0.0.1:8011/api/v2/feed?level=community' | head -c 300
echo
