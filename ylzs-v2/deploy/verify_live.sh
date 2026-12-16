#!/usr/bin/env bash
# 部署后自查（在服务器上跑）：bash /opt/verify_live.sh
#
# 为什么单独写一份，而不是在 deploy.sh 里多打几行：
#   deploy.sh 打的是「部署这一刻」的输出，看的人是我；
#   这份打的是「现在线上是什么样」，看的人是队长和评委 ——
#   判据要写成一眼能对上的样子（该是多少、实际是多少），
#   不需要懂后端，也能判断这次到底换没换上新版。
#
# 一条命令，九项，全部逐项打 ✓ / ✗。

set -uo pipefail

PASS=0
FAIL=0
ok()   { PASS=$((PASS+1)); printf '  \033[1;32m✓\033[0m %s\n' "$*"; }
bad()  { FAIL=$((FAIL+1)); printf '  \033[1;31m✗\033[0m %s\n' "$*"; }
head_() { printf '\n\033[1m%s\033[0m\n' "$*"; }

V2=http://127.0.0.1:8011

head_ "1/9 包版本（换了新版这里一定变）"
V="$(cat /opt/ylzs/web/version.txt 2>/dev/null || true)"
if [[ -n "$V" ]]; then ok "version.txt = $V"; else bad "没有 /opt/ylzs/web/version.txt —— 包偏旧"; fi
SERVED="$(curl -s --max-time 3 http://127.0.0.1/version.txt 2>/dev/null || true)"
if [[ "$SERVED" == "$V" && -n "$V" ]]; then
  ok "nginx 发出去的也是同一份（手机看到的就是新版）"
else
  bad "nginx 发的和盘上的不一致：盘上[$V] 网上[$SERVED]"
fi

head_ "2/9 三个服务在跑"
for s in ylzs ylzs-v2 nginx; do
  st="$(systemctl is-active "$s" 2>/dev/null || echo none)"
  [[ "$st" == "active" ]] && ok "$s = active" || bad "$s = $st（看 journalctl -u $s -n 40 --no-pager）"
done

head_ "3/9 页面数（应 22）"
N="$(find /var/www/ylzs/web -maxdepth 1 -name '*.html' | wc -l | tr -d ' ')"
[[ "$N" == "22" ]] && ok "22 个页面" || bad "只有 $N 个页面（应 22）"
for p in welcome.html chat.html elf.html elfadopt.html ops.html; do
  [[ -f "/var/www/ylzs/web/$p" ]] && ok "$p 在" || bad "$p 不在"
done
LEAK="$(find /var/www/ylzs/web -maxdepth 1 -name '_*.html' | wc -l | tr -d ' ')"
[[ "$LEAK" == "0" ]] && ok "内部验收页没发出去" || bad "有 $LEAK 个 _*.html 被发出去了"

head_ "4/9 主线后端（8010）"
curl -fsS --max-time 4 http://127.0.0.1:8010/healthz >/dev/null 2>&1 \
  && ok "/healthz 通" || bad "/healthz 不通（nginx → 8010 断了）"

head_ "5/9 v2 后端 + 三块现场证据"
H="$(curl -s --max-time 6 $V2/api/v2/health 2>/dev/null || true)"
if [[ -z "$H" ]]; then
  bad "8011 没有任何返回"
else
  pick() { printf '%s' "$H" | python3 -c "import json,sys
d=json.load(sys.stdin)
print($1)" 2>/dev/null || echo "?"; }
  F="$(pick "d.get('facts',{}).get('n')")"
  SS="$(pick "d.get('session_store')")"
  CS="$(pick "d.get('community_store')")"
  AK="$(pick "d.get('anti',{}).get('ok')")"
  AS="$(pick "d.get('asr',{}).get('backend')")"
  OC="$(pick "d.get('ocr',{}).get('backend')")"
  OW="$(pick "d.get('ocr',{}).get('last_why')")"
  [[ "$F" == "62" ]] && ok "常识库 $F 条" || bad "常识库 $F 条（应 62）"
  [[ "$SS" == "redis" ]] && ok "会话存 Redis（接云证据 1）" \
    || bad "会话存 $SS（应 redis；memory 表示 DCS 没连上，看 session_store_error）"
  [[ "$CS" == "mysql" ]] && ok "社区存 RDS MySQL（接云证据 2）" \
    || bad "社区存 $CS（应 mysql；json 表示退回本地文件）"
  [[ "$AK" == "True" ]] && ok "今天反诈内容取到了" || bad "反诈内容没取到（页面会退回本地八条并写明日期）"
  [[ "$AS" == "sis" ]] && ok "语音识别 SDK 就绪" || bad "语音识别 $AS（AK/SK 没配或 SDK 缺）"
  # 图片认字（2026-11-24 加）：老人发截图是靠这个活的，别只看「装了没」，
  # 要看能不能真调出去 —— last_why 里会写清楚是没密钥、没装包还是被内网拦了。
  if [[ "$OC" == "ocr" ]]; then
    ok "图片认字就绪（老人发截图能认字）"
    # 2026-11-25 加：只看「装了没」不够，要真调一次。
    # 送一张 64×64 纯白图（没字）：正常返回 200(空) 或 422(图里没字)，
    # 两者都证明「密钥、网络、服务开通」这三级全通了。
    #   401 → 密钥不对/签名不对（APIGW.0301）
    #   403 → 控制台里「文字识别 OCR」没开通（这是唯一必须人工点一下的）
    #   502 → 见行尾原因（内网 DNS、超时、SDK 版本）
    PROBE="$(python3 - <<'PYEOF' 2>/dev/null || echo "0 探测脚本没跑起来"
import base64, json, struct, urllib.error, urllib.request, zlib
def ch(t, d):
    c = t + d
    return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
ihdr = struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)
raw = b"".join(b"\x00" + b"\xff" * 192 for _ in range(64))
png = (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr)
       + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))
body = json.dumps({"image": "data:image/png;base64," + base64.b64encode(png).decode()}).encode()
req = urllib.request.Request("http://127.0.0.1:8011/api/v2/ocr", data=body,
                             headers={"Content-Type": "application/json"})
try:
    r = urllib.request.urlopen(req, timeout=30)
    print(r.status, r.read().decode()[:120])
except urllib.error.HTTPError as e:
    print(e.code, e.read().decode()[:160])
except Exception as e:
    print(0, type(e).__name__ + ": " + str(e))
PYEOF
)"
    printf '      真调一次 → %s\n' "$PROBE"
    case "${PROBE%% *}" in
      200|422) printf '      \033[1;32m认字链路通（白图没字，认出空是正常的）\033[0m\n' ;;
      501)     printf '      \033[1;31m本机没配好，发图会回「这个版本还认不了图」\033[0m\n' ;;
      401|403) printf '      \033[1;31m华为云侧没过：401 密钥、403 服务没开通（控制台开通「文字识别 OCR」）\033[0m\n' ;;
      *)       printf '      \033[1;33m没调通，原因在上行末尾\033[0m\n' ;;
    esac
  else
    bad "图片认字没就绪（$OC）。发图会回「这个版本还认不了图」；原因见下面这条"
    [[ -n "$OW" && "$OW" != "?" ]] && printf '      原因：%s\n' "$OW"
  fi
fi

head_ "6/9 四句话（这是产品本身，不是环境）"
say() {
  printf '    问：%s\n' "$2"
  R="$(curl -s --max-time 25 -X POST $V2/api/v2/chat \
        -H 'Content-Type: application/json' \
        -d "{\"session_id\":\"$1\",\"text\":\"$2\"}" 2>/dev/null || true)"
  T="$(printf '%s' "$R" | python3 -c "import json,sys
d=json.load(sys.stdin)
r=(d.get('replies') or [{}])[0]
print((r.get('final_text') or '').replace(chr(10),' ')[:70])" 2>/dev/null || echo '(没解析出来)')"
  printf '    答：%s\n\n' "$T"
}

say vs1 "刚刚警方给我打电话说我银行卡被冻结了，需要支付解冻手续，我卡里还有三千块呢"
say vs2 "我孙子三岁还不会说话"
say vs3 "血压 185 115"
say vs4 "有人让我转账"

printf '  \033[2m上面四句要能看出：冻结那句点破「没人让您交解冻费」并给银行号；\n'
printf '  三岁不会说话要「别等，几天内挂儿童保健科」；血压要「现在就找人」；\n'
printf '  转账要「谁让您转的谁就是想骗您」。这四句是答辩时必问的。\033[0m\n'

head_ "7/9 社区三段（hot / pending / latest）"
FEED="$(curl -s --max-time 6 "$V2/api/v2/feed?level=community" 2>/dev/null || true)"
if printf '%s' "$FEED" | grep -q '"latest"'; then
  CNT="$(printf '%s' "$FEED" | python3 -c "import json,sys
d=json.load(sys.stdin)
print(len(d.get('latest') or []))" 2>/dev/null || echo 0)"
  [[ "$CNT" -gt 0 ]] && ok "最新栏 $CNT 条" || bad "最新栏 0 条（库里没帖，社区页会是空的）"
else
  bad "feed 没回三段结构"
fi

head_ "8/9 投诉台（运营用，没配口令就该拒）"
C="$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 $V2/api/v2/complaint 2>/dev/null || echo 000)"
case "$C" in
  403) ok "没带口令 → 403（配了口令，对的）" ;;
  503) ok "没配 OPS_TOKEN → 503（对的；要用投诉台就在 service 里加 Environment=OPS_TOKEN=…）" ;;
  200) bad "不带口令就返回 200 —— 投诉内容在裸奔，必须配 OPS_TOKEN" ;;
  *)   bad "返回 $C" ;;
esac

head_ "9/9 手机入口（https 8443，语音要它）"
DOMF=/etc/ylzs-domain
if [[ ! -f "$DOMF" ]]; then
  bad "没装证书（缺 /etc/ylzs-domain）—— 手机只能开 http://IP/，按住说话用不了"
else
  DOM="$(cat "$DOMF" 2>/dev/null || true)"
  if [[ ! -f /etc/nginx/ssl/ylzs.crt ]]; then
    bad "有域名 $DOM 但证书不在 /etc/nginx/ssl/ylzs.crt"
  elif ! openssl x509 -in /etc/nginx/ssl/ylzs.crt -noout -checkend 0 >/dev/null 2>&1; then
    bad "证书过期了（$DOM）——回华为云续一张"
  else
    ED="$(openssl x509 -in /etc/nginx/ssl/ylzs.crt -noout -enddate | cut -d= -f2)"
    ok "证书有效到 $ED（域名 $DOM）"
    # 证书覆盖的域名里有没有它
    SAN="$(openssl x509 -in /etc/nginx/ssl/ylzs.crt -noout -ext subjectAltName 2>/dev/null | tr -d ' ' | tr ',' '\n' | sed -n 's/^DNS://p' | paste -sd' ' -)"
    if echo " ${SAN:-} " | grep -q " $DOM "; then
      ok "证书覆盖 $DOM"
    else
      bad "证书覆盖的是[${SAN:-读不出}]，配的是[$DOM] —— 手机浏览器会报不安全"
    fi
    C9="$(curl -sk -o /dev/null -w '%{http_code}' -m 8 "https://127.0.0.1:8443/" --resolve "$DOM:8443:127.0.0.1" 2>/dev/null || echo 000)"
    if [[ "$C9" == "200" ]]; then
      ok "https://$DOM:8443/ 返回 200"
      printf '  \033[2m手机打开上面这个地址。提示「非标准端口」点「继续访问」即可，\033[0m\n'
      printf '  \033[2m那只是说端口不是 443，不是证书有问题。\033[0m\n'
    else
      bad "本机访问 8443 返回 $C9（nginx 没监听 8443？跑一次 bash /opt/ssl_cert.sh $DOM）"
    fi
  fi
fi

printf '\n\033[1m合计：通过 %d 项，未通过 %d 项\033[0m\n' "$PASS" "$FAIL"
if [[ "$FAIL" -gt 0 ]]; then
  printf '\n把整段输出发给队长，不用自己判断。\n'
  exit 1
fi
if [[ -f /etc/ylzs-domain ]]; then
  printf '\n全绿。手机连 4G 打开 https://%s:8443/ 就能实测了。\n' "$(cat /etc/ylzs-domain)"
else
  printf '\n全绿。手机连 4G 打开 http://<公网IP>/ 就能实测了（语音要装证书才有）。\n'
fi
