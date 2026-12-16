#!/usr/bin/env bash
# 给站点开 https。默认端口 8443 —— 大陆 ECS 上，未备案域名连 443 也可能被拦，
# 而非标端口不拦；证书跟端口无关，功能一模一样。
# 手机访问： https://你的域名:8443/
#
# 四种用法（按顺序用，第一遍走 dns1 → dns2）：
#   bash https.sh 你的域名 dns1        # 第一步：打印一条 TXT 记录，去域名控制台加上
#   bash https.sh 你的域名 dns2        # 第二步：记录生效后跑这条，完成签发并配 nginx
#   bash https.sh 你的域名 webroot     # 一步到位（仅当 80 端口外网可达、域名已备案）
#   bash https.sh 你的域名 config-only # 证书没动，只按现有证书重写 nginx 配置
#
# 端口想用别的： PORT=443 bash https.sh ...
set -euo pipefail

PORT="${PORT:-8443}"
MODE="dns1"
DOM=""

for a in "$@"; do
  case "$a" in
    dns1|dns2|webroot|config-only) MODE="$a" ;;
    -*) echo "不认识的参数：$a"; exit 1 ;;
    *)  DOM="$a" ;;
  esac
done

die() { printf '\033[1;31m✗ %s\033[0m\n' "$1"; exit 1; }
ok()  { printf '\033[1;32m✓ %s\033[0m\n' "$1"; }
say() { printf '%s\n' "$1"; }

[[ $(id -u) -eq 0 ]] || die "要 root 跑"
[[ -n "$DOM" ]] || die "没给域名。用法：bash https.sh 你的域名 dns1"

CRT=/etc/nginx/ssl/ylzs.crt
KEY=/etc/nginx/ssl/ylzs.key
SNIP=/etc/nginx/snippets/ylzs-common.conf
NGX=/etc/nginx/sites-available/ylzs
ACME="$HOME/.acme.sh/acme.sh"
mkdir -p /etc/nginx/ssl /etc/nginx/snippets /var/www/acme

# ── 1. 公共 location 段：80 和 443 共用同一份，避免两边写法漂移 ──────────
write_snip() {
  cat > "$SNIP" <<'SNIPEOF'
    root /var/www/ylzs/web;
    index index.html;
    charset utf-8;
    client_max_body_size 10m;

    # ── 压缩：这条是给 ECS 小出口带宽准备的（2026-12-01 加）──────────────
    # 为什么必须开：/api/v2/facts 返回 62 条常识全文，未压缩 51 KB。
    # ECS 的 EIP 是按流量计费的 1 Mbps 出口，实测下载 66 KB/s，
    # 于是「打开常识库手册页」要等 0.8 秒，线路抖一抖就 2.5 秒、最慢量到 9 秒。
    # 而服务自己算这些只用 3 毫秒 —— 慢的从头到尾都是传字节。
    # 压完约 8 KB，老人手机上解压几乎不花时间，这一项直接从 0.8 s 掉到 0.15 s。
    gzip              on;
    gzip_vary         on;
    gzip_comp_level   5;
    gzip_min_length   1024;          # 几百字节的 /health 不值得压
    gzip_proxied      any;           # 反代后面的响应也要压
    gzip_types        application/json application/javascript
                      text/css text/plain text/xml
                      application/xml image/svg+xml;
    # 不压 text/html：nginx 默认就压它，重复写反而容易看漏。

    # 证书续期验证走这里，与业务无关
    location ^~ /.well-known/acme-challenge/ { root /var/www/acme; }

    # v2 薄后端。^~ 保证 /api/v2/ 不被下面的 /api/ 抢走
    location ^~ /api/v2/ {
        proxy_pass http://127.0.0.1:8011;
        proxy_http_version 1.1;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8010;
        proxy_http_version 1.1;
        proxy_set_header Host              $host;
        proxy_set_header X-Real-IP         $remote_addr;
        proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 30s;
    }

    location = /healthz      { proxy_pass http://127.0.0.1:8010; }
    location = /openapi.json { proxy_pass http://127.0.0.1:8010; }
    location /docs           { proxy_pass http://127.0.0.1:8010; }
    location /static/        { proxy_pass http://127.0.0.1:8010; }

    location / {
        try_files $uri $uri/ =404;
        add_header Cache-Control "no-cache, must-revalidate" always;
    }

    location /assets/ {
        add_header Cache-Control "no-cache, must-revalidate" always;
    }
SNIPEOF
}

# ── 2. 站点配置：80 保 IP 直连（证书出问题时的退路），域名跳 https ──────
write_conf() {
  write_snip
  cat > "$NGX" <<NGXEOF
# 80：用 IP 直连照旧能用。这是退路 —— 证书出任何问题，
# 手机把 https 那串忘掉、打 http://公网IP 就还能演示。
server {
    listen 80 default_server;
    listen [::]:80 default_server;
    server_name _;
    include snippets/ylzs-common.conf;
}

# 域名的 80 一律送去 https（未备案时这段本来也进不来，留着不碍事）
server {
    listen 80;
    listen [::]:80;
    server_name $DOM;
    return 301 https://\$host:$PORT\$request_uri;
}

# 443/8443：真正给手机用的入口
server {
    listen $PORT ssl http2 default_server;
    listen [::]:$PORT ssl http2 default_server;
    server_name $DOM;

    ssl_certificate     $CRT;
    ssl_certificate_key $KEY;
    ssl_protocols       TLSv1.2 TLSv1.3;
    ssl_ciphers         ECDHE-ECDSA-AES128-GCM-SHA256:ECDHE-RSA-AES128-GCM-SHA256:ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:ECDHE-RSA-CHACHA20-POLY1305:ECDHE-ECDSA-CHACHA20-POLY1305;
    ssl_prefer_server_ciphers off;
    ssl_session_cache   shared:YLZSSSL:10m;
    ssl_session_timeout 1d;

    # 故意不开 HSTS：万一证书过期没续上，浏览器会死锁在 https 打不开，
    # 现场没法临时退回 http 演示。这条是有意留的口子，别当成漏配。
    include snippets/ylzs-common.conf;
}
NGXEOF
  rm -f /etc/nginx/sites-enabled/default
  ln -sfn "$NGX" /etc/nginx/sites-enabled/ylzs
  if ! nginx -t >/tmp/ngx-test.log 2>&1; then
    cat /tmp/ngx-test.log
    die "nginx 配置有错，上面是原文。老配置没被删，先别慌"
  fi
  systemctl reload nginx
  ok "nginx 已按 https 配置重载（端口 $PORT）"
}

# 只改配置，证书不动
if [[ "$MODE" == "config-only" ]]; then
  [[ -f "$CRT" && -f "$KEY" ]] || die "证书不在 $CRT，先用 dns1/dns2 签一张"
  echo "$DOM" > /etc/ylzs-domain
  write_conf
  say ""
  say "访问地址： https://$DOM:$PORT/"
  exit 0
fi

if [[ -f "$CRT" && -f "$KEY" ]]; then say "已经有证书了，本次只重签（会覆盖旧证书）。"; fi
echo "$DOM" > /etc/ylzs-domain

# ── 3. 装 acme.sh ────────────────────────────────────────────────
if [[ ! -f "$ACME" ]]; then
  say "装 acme.sh …"
  if ! curl -fsSL --max-time 30 https://get.acme.sh | sh -s email="admin@$DOM" >/tmp/acme-install.log 2>&1; then
    tail -5 /tmp/acme-install.log || true
    die "acme.sh 装不上（可能是境外网络问题）。重跑一次，或把上面 5 行发我"
  fi
  ok "acme.sh 已装"
fi
"$ACME" --set-default-ca --server letsencrypt >/dev/null 2>&1 || true

install_cert() {
  "$ACME" --install-cert -d "$DOM" \
    --key-file "$KEY" --fullchain-file "$CRT" \
    --reloadcmd "systemctl reload nginx" >/tmp/acme-install-cert.log 2>&1 || {
      # 手动 dns 模式没有 renew 配置，install-cert 会失败，直接拷
      local d="$HOME/.acme.sh/$DOM"
      if [[ -d "${d}_ecc" ]]; then d="${d}_ecc"; fi
      [[ -f "$d/$DOM.key" ]] || { tail -20 /tmp/acme-install-cert.log; die "证书文件没找到，见上面日志"; }
      cp "$d/$DOM.key" "$KEY"
      cp "$d/fullchain.cer" "$CRT"
    }
  chmod 600 "$KEY"
  ok "证书已就位：$CRT（$(openssl x509 -in "$CRT" -noout -enddate 2>/dev/null | cut -d= -f2)）"
}

DNS_AGAIN="--yes-I-know-dns-manual-mode-enough-go-ahead-please"

case "$MODE" in
  dns1)
    say ""
    say "第一步：生成验证记录。下面会打印一条 TXT，请去域名控制台加上。"
    say "—————————————————————————————————————————————"
    set +e
    "$ACME" --issue -d "$DOM" --dns --keylength 2048 $DNS_AGAIN 2>&1 | tee /tmp/acme-dns.log | grep -E 'Domain:|TXT value|_acme-challenge|Please add|Add the following' || true
    set -e
    if grep -q 'Verify error\|Timeout\|Can not' /tmp/acme-dns.log 2>/dev/null; then
      say ""
      say "上面如果出现报错，多半是 acme.sh 版本太老，跑： \"$ACME\" --upgrade 后再试一次。"
    fi
    say "—————————————————————————————————————————————"
    say ""
    say "照上面的 TXT value 加一条记录："
    say "  主机记录： _acme-challenge   （有的控制台要写 _acme-challenge.$DOM 全名）"
    say "  记录类型： TXT"
    say "  记录值：   上面打印的那串（很长，带引号就一起去掉引号）"
    say "  TTL：      600"
    say ""
    say "加完等 1～2 分钟，然后跑第二条："
    say "  bash /opt/https.sh $DOM dns2"
    ;;
  dns2)
    say "第二步：验证并签发 …"
    set +e
    "$ACME" --renew -d "$DOM" --keylength 2048 $DNS_AGAIN 2>&1 | tee /tmp/acme-dns2.log | tail -20
    set -e
    if grep -q 'Verify error\|Timeout\|not valid' /tmp/acme-dns2.log 2>/dev/null; then
      say ""
      say "验证没过。多数是 TXT 还没生效。过 3 分钟重跑这条；"
      say "还不过就确认主机记录写的是 _acme-challenge 而不是 _acme-challenge.$DOM 漏了后缀。"
      exit 1
    fi
    install_cert
    write_conf
    say ""
    ok "搞定。手机浏览器打开："
    printf '\n  \033[1;32mhttps://%s:%s/\033[0m\n\n' "$DOM" "$PORT"
    say "第一次打开如果显示证书有效就直接进；如果提示不安全，说明签的不是这个域名，把域名发我。"
    say ""
    say "注意：手动 DNS 模式不会自动续期，证书 90 天到期。"
    say "到期前跑  bash /opt/https.sh $DOM dns1  →  dns2  再来一遍即可。"
    ;;
  webroot)
    say "用 80 端口验证签发 …"
    "$ACME" --issue -d "$DOM" --webroot /var/www/acme --keylength 2048 \
      2>&1 | tail -12 || {
        say ""
        say "80 端口验证失败 —— 大陆未备案域名的 80 会被拦，这是正常的。"
        say "改用两步法： bash /opt/https.sh $DOM dns1"
        exit 1
      }
    install_cert
    write_conf
    ok "搞定： https://$DOM:$PORT/"
    ;;
  *)
    die "模式不对：$MODE"
    ;;
esac
