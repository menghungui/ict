#!/usr/bin/env bash
# ── SIS 网络兜底（2026-11-21）────────────────────────────────────
# 什么时候需要跑这个：
#   deploy.sh 自检里还出现 "inner network client should use VPC endpoint"，
#   或者 /api/v2/health 的 asr.net 还是 dns-public / dns-fail。
#   说明代码里那个「进程内钉 DNS」没生效，改用系统级钉。
#
# 原理：ECS 和 SIS 同在北京四时，VPC 的 DNS 把 sis-ext.* 解析到 100.125.x.x
#   （华为云内网服务段），APIG 认出源是内网客户端就只许走 VPCEP。
#   在 /etc/hosts 里把这个域名指到 APIG 公网入口，请求就从 EIP 出去了。
#   域名不变，所以 TLS 的 SNI 和证书校验都不受影响。
#
# 为什么不用改 /etc/resolv.conf：那会连带影响其它域名解析（DCS 之类）。
#   /etc/hosts 只作用于这一个域名，出问题删一行就回滚。
#
# 用法（服务器上，root）：
#   bash /opt/sis_net_fix.sh              # 用默认 IP
#   bash /opt/sis_net_fix.sh 1.2.3.4      # 公网入口 IP 变了就传新的
set -euo pipefail

IP="${1:-119.3.251.87}"
HOST="sis-ext.cn-north-4.myhuaweicloud.com"
BAK="/etc/hosts.bak.$(date +%Y%m%d-%H%M%S)"

echo "== 1. 现在解析到哪 =="
getent hosts "$HOST" || echo "   （解析不出来）"

echo
echo "== 2. 备份 /etc/hosts → $BAK =="
cp -p /etc/hosts "$BAK"
echo "   已备份"

echo
echo "== 3. 写入 $IP $HOST =="
sed -i "/[[:space:]]${HOST}\$/d" /etc/hosts
printf '%s %s\n' "$IP" "$HOST" >> /etc/hosts
echo "   现在解析到："
getent hosts "$HOST" | sed 's/^/     /'

echo
echo "== 4. 重启 v2 服务 =="
systemctl restart ylzs-v2
sleep 3

echo
echo "== 5. /api/v2/health 里的 asr =="
curl -s --max-time 5 http://127.0.0.1:8011/api/v2/health \
  | /opt/ylzs/venv/bin/python -c 'import json,sys; d=json.load(sys.stdin).get("asr",{}); print("   ", json.dumps(d, ensure_ascii=False))' \
  || echo "   health 取不到，看 journalctl -u ylzs-v2 -n 30"

echo
echo "== 6. 送 1 秒静音试识别（只看通不通）=="
/opt/ylzs/venv/bin/python - <<'PYEOF' || true
import base64, io, json, urllib.error, urllib.request, wave
sr = 16000
buf = io.BytesIO()
w = wave.open(buf, "wb")
w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
w.writeframes(b"\x00\x00" * sr)
w.close()
b64 = base64.b64encode(buf.getvalue()).decode()
req = urllib.request.Request(
    "http://127.0.0.1:8011/api/v2/asr",
    data=json.dumps({"audio": b64, "fmt": "wav", "dialect": "mandarin"}).encode(),
    headers={"Content-Type": "application/json"})
try:
    r = urllib.request.urlopen(req, timeout=40)
    print("   返回", r.status, r.read().decode()[:300])
except urllib.error.HTTPError as e:
    body = e.read().decode()[:400]
    print("   返回", e.code, body)
    if "inner network" in body:
        print("   >>> 还是内网限制。把这段发给队长")
    elif "没听清" in body or "识别结果为空" in body or "空" in body:
        print("   >>> 网络与鉴权已通（静音没字，属正常）")
except Exception as e:
    print("   调用失败：", type(e).__name__, e)
PYEOF

echo
echo "== 回滚方法 =="
echo "   cp $BAK /etc/hosts && systemctl restart ylzs-v2"
