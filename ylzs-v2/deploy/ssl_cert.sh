#!/usr/bin/env bash
# 把华为云下载的 Nginx 格式证书装上去，并把站点开在 8443。
#
# 用法（在服务器上、root 跑）：
#   bash /opt/ssl_cert.sh example.com /opt/xxx_bundle.crt /opt/xxx.key
#
# 为什么不用 acme.sh：证书已经在华为云买好了（DigiCert DV，1 年）。
# acme.sh 是给「没有证书」的人用的，手动 DNS 模式还得自己加 TXT，
# 而且 90 天就得重来一次。既然钱已经花了，就用买的那张。
#
# 这个脚本只干三件事：验一遍证书对不对 → 放到 nginx 认的位置 → 重写配置开 8443。
# 它不会碰数据、不会重启后端，失败也不会把现有 80 站点弄坏。
set -euo pipefail

PORT="${PORT:-8443}"
CRT=/etc/nginx/ssl/ylzs.crt
KEY=/etc/nginx/ssl/ylzs.key

die() { printf '\033[1;31m✗ %s\033[0m\n' "$1"; exit 1; }
ok()  { printf '\033[1;32m✓ %s\033[0m\n' "$1"; }
say() { printf '%s\n' "$1"; }

[[ $(id -u) -eq 0 ]] || die "要 root 跑"

DOM="${1:-}"
SRC_CRT="${2:-}"
SRC_KEY="${3:-}"

if [[ -z "$DOM" ]]; then
  say "用法一（推荐，文件放 /opt/cert/ 里）："
  say "  mkdir -p /opt/cert"
  say "  # 把 zips 里的 .crt 和 .key 传进 /opt/cert/"
  say "  bash /opt/ssl_cert.sh example.com"
  say ""
  say "用法二（直接指路径）："
  say "  bash /opt/ssl_cert.sh 域名 /路径/证书.crt /路径/私钥.key"
  say ""
  say "华为云下载的 Nginx 格式解压后一般是这样："
  say "  xxx_chain.crt   ← 或者 xxx_bundle.crt，含中间 CA，用这个"
  say "  xxx.key         ← 私钥"
  say "  xxx.csr         ← 不用管"
  say ""
  say "整个 zip 直接传上来也没问题： unzip -o 证书.zip -d /opt/cert"
  exit 1
fi

# 没给路径就在 /opt/cert 和 /opt 下自己找。老人级操作用户不该被迫记文件名。
if [[ -z "$SRC_CRT" || -z "$SRC_KEY" ]]; then
  say "没给文件路径，自己在 /opt/cert、/opt 下找 …"
  if [[ -z "$SRC_CRT" ]]; then
    # 优先 *_chain.crt / *_bundle.crt（带中间 CA），其次任意 .crt
    SRC_CRT=$(find /opt/cert /opt -maxdepth 1 -type f -name '*chain*.crt' 2>/dev/null | head -1)
    [[ -n "$SRC_CRT" ]] || SRC_CRT=$(find /opt/cert /opt -maxdepth 1 -type f -name '*bundle*.crt' 2>/dev/null | head -1)
    [[ -n "$SRC_CRT" ]] || SRC_CRT=$(find /opt/cert /opt -maxdepth 1 -type f -name '*.crt' 2>/dev/null | head -1)
    [[ -n "$SRC_CRT" ]] || SRC_CRT=$(find /opt/cert /opt -maxdepth 1 -type f \( -name '*.pem' -o -name '*.cer' \) 2>/dev/null | head -1)
  fi
  if [[ -z "$SRC_KEY" ]]; then
    SRC_KEY=$(find /opt/cert /opt -maxdepth 1 -type f -name '*.key' 2>/dev/null | head -1)
  fi
  [[ -n "$SRC_CRT" ]] || die "没找到证书文件。把 .crt 放进 /opt/cert/ 再跑，或者直接把路径写在第二个参数。"
  [[ -n "$SRC_KEY" ]] || die "没找到私钥 .key。它和解压出来的 .crt 在同一个 zip 里。"
  say "  证书：$SRC_CRT"
  say "  私钥：$SRC_KEY"
fi

[[ -f "$SRC_CRT" ]] || die "找不到证书文件：$SRC_CRT"
[[ -f "$SRC_KEY" ]] || die "找不到私钥文件：$SRC_KEY"

# ── 1. 先验，别把错的装上去 ──────────────────────────────────────
say "1/4 检查证书"
SUBJ=$(openssl x509 -in "$SRC_CRT" -noout -subject 2>/dev/null) \
  || die "这不像一张证书（可能传成了私钥或 csr）"

# 证书里的域名：先用 SAN，没有再看 CN
SANS=$(openssl x509 -in "$SRC_CRT" -noout -ext subjectAltName 2>/dev/null \
       | tr -d ' ' | tr ',' '\n' | sed -n 's/^DNS://p' | paste -sd' ' -)
[[ -n "$SANS" ]] || SANS=$(echo "$SUBJ" | sed -n 's/.*CN *= *\([^,]*\).*/\1/p')

if ! echo " $SANS " | grep -q " $DOM "; then
  say "  这张证书覆盖的是：${SANS:-（读不出）}"
  say "  你要配的是：       $DOM"
  die "对不上。要么域名填错了，要么下错了证书。别硬装 —— 浏览器会显示不安全。"
fi
ok "域名对得上：$SANS"

END=$(openssl x509 -in "$SRC_CRT" -noout -enddate 2>/dev/null | cut -d= -f2)
if ! openssl x509 -in "$SRC_CRT" -noout -checkend 0 >/dev/null 2>&1; then
  die "这张证书已经过期了（到期：$END）。回华为云重新申请。"
fi
ok "有效期到 $END"

# 证书和私钥必须是一对，不然 nginx 起来就是 502/握手失败
C_MOD=$(openssl x509 -in "$SRC_CRT" -noout -modulus 2>/dev/null | openssl md5)
K_MOD=$(openssl rsa -in "$SRC_KEY" -noout -modulus 2>/dev/null | openssl md5)
if [[ -n "$C_MOD" && -n "$K_MOD" && "$C_MOD" != "$K_MOD" ]]; then
  die "证书和私钥不配对（可能是两个不同批次下载的）。重新下一遍，别混着用。"
fi
ok "证书与私钥是同一对"

# ── 2. 放到 nginx 认的位置 ───────────────────────────────────────
say "2/4 安装证书"
mkdir -p /etc/nginx/ssl
cp "$SRC_CRT" "$CRT"
cp "$SRC_KEY" "$KEY"
chmod 644 "$CRT"
chmod 600 "$KEY"          # 私钥必须只有 root 能读
ok "$CRT / $KEY"

# ── 3. 重写 nginx 配置（80 保 IP 直连，8443 给手机用的 https）──────
say "3/4 生成 nginx 配置"
echo "$DOM" > /etc/ylzs-domain
[[ -f /opt/https.sh ]] || die "缺 /opt/https.sh，先 scp 上来： scp deploy/https.sh root@IP:/opt/"
PORT="$PORT" bash /opt/https.sh "$DOM" config-only

# ── 4. 自测 ─────────────────────────────────────────────────────
say "4/4 本机自测"
sleep 1
CODE=$(curl -sk -o /dev/null -w '%{http_code}' -m 8 "https://127.0.0.1:$PORT/" \
       --resolve "$DOM:$PORT:127.0.0.1" 2>/dev/null || echo 000)
if [[ "$CODE" == "200" ]]; then
  ok "本机访问 8443 返回 200 —— nginx 这头通了"
else
  say "  本机访问返回 $CODE，看一眼日志："
  say "    tail -20 /var/log/nginx/error.log"
  say "  常见原因：配置里 server_name 与证书域名不一致、或 8011 后端没起。"
fi

say ""
ok "服务器这头完事了。安全组不用动 —— 8443 早就放行了"
say "（12-01 实测：连 8443 抛 ConnectionRefusedError，说明包到了服务器、只是当时没监听。"
say "  再去加规则控制台会报「安全组规则重复」，别加。）"
say ""
say "手机浏览器打开："
printf '\n  \033[1;32mhttps://%s:%s/\033[0m\n\n' "$DOM" "$PORT"
say "手机如果提示「非标准端口，无法评估安全性」，点「继续访问」就进去了，"
say "那个提示只是说端口不是 443，不是证书有问题。"
