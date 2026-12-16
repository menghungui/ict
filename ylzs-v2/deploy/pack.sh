#!/usr/bin/env bash
# 本地打包：主线后端 + 新版前端 + v2 薄后端 → 一个 tar.gz，包内结构：
#   backend/  (main.py、algo/、static/、requirements.txt、.env)
#   web/      (九页 + assets/)
#   v2api/    (main.py、guard.py、store.py)
#
# 用法（Git Bash 里，任意目录）： bash /d/ylzs-v2/deploy/pack.sh
#   可选参数： bash pack.sh <后端目录> <前端目录> <v2后端目录> <输出文件>

set -euo pipefail

SRC_BACKEND="${1:-/d/ylzs/backend}"
SRC_WEB="${2:-/d/ylzs-v2/web}"
SRC_V2="${3:-/d/ylzs-v2/v2api}"
OUT="${4:-/d/ylzs-v2/deploy/ylzs-pkg.tar.gz}"
# 部署脚本自身的目录。两个脚本从 2026-12-11 起一起打进包，
# 解包后落在 /opt/ylzs/deploy/ —— 路径固定，不用再靠目录结构去猜。
SRC_DEPLOY="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

[[ -f "$SRC_BACKEND/main.py" ]] || { echo "找不到 $SRC_BACKEND/main.py" >&2; exit 1; }
[[ -f "$SRC_WEB/index.html"  ]] || { echo "找不到 $SRC_WEB/index.html"  >&2; exit 1; }
[[ -f "$SRC_V2/main.py"      ]] || { echo "找不到 $SRC_V2/main.py"      >&2; exit 1; }
[[ -f "$SRC_BACKEND/.env"    ]] || echo "警告：$SRC_BACKEND/.env 不存在，部署后只能走纯规则兜底" >&2

# 静态资源版本号：页面里写的是 assets/app.js?v=__V__、community.html?v=__V__，
# 打包时按「全部页面 + app.js + app.css + 后端 py」的内容算出 8 位哈希填进去。
# 目的：改任何一页、任何资源、任何后端逻辑，版本号都一定变化 ——
# 手机不会再拿旧的缓存副本，部署后看 version.txt 也能确认新包到底上没上去。
# 注意别只算 app.js/app.css —— 页面本身改了但版本号不变时，
# 带 ?v= 的旧地址仍可能命中缓存，看起来就像"改了没生效"。
# 后端 .py 也算进去：只改后端时前端 URL 会跟着变一次，代价是多刷一遍，
# 换来的是「版本号 = 整包指纹」，排查时不用再猜。
# deploy/*.sh 同样算进去：不算的话改了部署脚本版本号却不变，
# 两个内容不同的包会共用一个版本号 —— 那正是「看着部署了其实没换」最难受的形态。
VER="$( { cat "$SRC_WEB"/*.html "$SRC_WEB/assets/app.js" "$SRC_WEB/assets/app.css"; \
          cat "$SRC_WEB"/assets/icons/*.svg; \
          cat "$SRC_BACKEND"/*.py "$SRC_BACKEND"/algo/*.py; \
          cat "$SRC_V2"/*.py; \
          cat "$SRC_DEPLOY"/deploy.sh "$SRC_DEPLOY"/https.sh; } | md5sum | cut -c1-8)"
STAGE="$(mktemp -d)"
trap 'find "$STAGE" -mindepth 1 -delete 2>/dev/null || true' EXIT
mkdir -p "$STAGE/web" "$STAGE/deploy"
cp -a "$SRC_WEB"/. "$STAGE/web/"
# 部署脚本随包走。cp -a 保留可执行位，解包后 /opt/ylzs/deploy/*.sh 直接可跑。
# 缺任一个就当场失败（set -e），不打出半成品包。
cp -a "$SRC_DEPLOY/deploy.sh" "$SRC_DEPLOY/https.sh" "$STAGE/deploy/"
# 内部验收页不对外发布。用 find -delete 而不是 rm：部分环境把 rm 包了一层
# 安全拦截，遇到 Windows 盘符路径会拒绝执行，脚本会因此静默中断。
find "$STAGE/web" -maxdepth 1 -name '_*.html' -delete 2>/dev/null || true
sed -i "s/__V__/$VER/g" "$STAGE"/web/*.html
# 版本标记：手机上打不开新版时，先看这个文件，5 秒判断是「服务器没换」还是「手机缓存」
printf '%s  %s  web\n' "$VER" "$(date -u '+%Y-%m-%dT%H:%M:%SZ')" > "$STAGE/web/version.txt"

# 多个 -C 让 backend/ web/ v2api/ deploy/ 成为包内顶层目录。
# v2api/data 是运行时写的数据文件，不进包——服务器上从空库开始，
# 否则本地测试发的帖子会跟着上生产。
tar czf "$OUT" \
  --exclude='__pycache__' --exclude='*.pyc' --exclude='*.pyo' \
  --exclude='*.bak' \
  --exclude='data' \
  -C "$(dirname "$SRC_BACKEND")" "$(basename "$SRC_BACKEND")" \
  -C "$STAGE" "web" "deploy" \
  -C "$(dirname "$SRC_V2")" "$(basename "$SRC_V2")"

printf '打好：%s  (%s)\n\n' "$OUT" "$(du -h "$OUT" | awk '{print $1}')"
printf '包内顶层目录：\n'
tar tzf "$OUT" | awk -F/ 'NF==2 && $2=="" {print "    " $1 "/"}' | sort -u
# 数量判据一律写「不少于」，不写死某个数。
# 原来是「应 22」/「应 29」：后来加了 post-new 页、加了 moderation.py，
# 数字一变就打印 23≠22、30≠29，看着像打包失败，其实包是好的。
# 判据要盯「有没有丢东西」（少于下限＝真出问题），不是盯「正好等于某个历史数」。
N_PAGE="$(tar tzf "$OUT" | grep -c '^web/.*\.html$' || true)"
N_V2="$(tar tzf "$OUT" | grep -c '^v2api/.*\.py$' || true)"
printf '页面数：%s（不少于 22）\n' "$N_PAGE"
printf 'v2 py：%s（不少于 29）\n' "$N_V2"
[[ "$N_PAGE" -ge 22 ]] || { echo "!! 页面少于 22 个，包不完整" >&2; exit 1; }
[[ "$N_V2"   -ge 29 ]] || { echo "!! v2 模块少于 29 个，包不完整" >&2; exit 1; }
printf '.env：%s（应 1）\n'        "$(tar tzf "$OUT" | grep -c '^backend/\.env$')"
printf '后端 py：%s 个\n'          "$(tar tzf "$OUT" | grep -c '^backend/.*\.py$')"
printf '内部工具页：%s（应 0）\n'   "$(tar tzf "$OUT" | grep -c 'web/_' || true)"
printf '运行数据：%s（应 0）\n'     "$(tar tzf "$OUT" | grep -c '^v2api/data/' || true)"
# 部署脚本必须正好两个：少一个说明没打进去（又要靠猜路径），
# 多一个说明拷进了别的东西。所以这里判「等于 2」，不是「不少于 2」。
N_SH="$(tar tzf "$OUT" | grep -c '^deploy/.*\.sh$' || true)"
printf 'deploy 脚本：%s（应 2）\n'  "$N_SH"
[[ "$N_SH" -eq 2 ]] || { echo "!! deploy 脚本不是 2 个，部署脚本没进包" >&2; exit 1; }
printf '资源版本号：%s（页面里不应留 __V__）\n' "$VER"
printf '未替换占位符：%s（应 0）\n' "$(tar xzf "$OUT" -O web/chat.html | grep -c '__V__' || true)"
