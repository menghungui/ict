"""390px 宽度下，五档字号 × 全部页面的横向溢出检查。

无头 Edge 窗口最小约 500px 宽，所以把 .phone 钉成 390px 来量。
每个页面只启动一次浏览器，页面内循环五档字号，结果写进 <pre> 再从 --dump-dom 取。

走本地 http 服务而不是 file://：file:// 下浏览器会丢掉 CSS mask 图标，
量出来的宽度和真机不一致（图标占的那点宽度消失了）。见 deploy/shotsrv.py。

用法：python deploy/check_overflow.py
"""
import glob
import json
import os
import re
import subprocess

import shotsrv

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, "web")
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
# 设置页给的五档：小 / 标准 / 大 / 特大 / 超大。
# 原来只测了 4 档（漏了 s、m），少测两档等于没测最坏情况——按 UI 全测。
FS = ["s", "m", "l", "xl", "xxl"]

PAGES = sorted(
    os.path.basename(p) for p in glob.glob(os.path.join(WEB, "*.html"))
    if not os.path.basename(p).startswith("_")
    and os.path.basename(p) not in ("index.html",)
)

PROBE = """
<script>
setTimeout(function(){
  // position:fixed 的元素按视口定位（browse.html 的桌宠就是，孩子也跟着走），
  // 拿它跟 .phone 比一定报假警：真机上 .phone 就是视口，不会溢出。
  function anchoredToViewport(el, stop){
    for (var e = el; e && e !== stop; e = e.parentElement) {
      if (getComputedStyle(e).position === "fixed") return true;
    }
    return false;
  }
  var ph = document.querySelector(".phone");
  if (ph) { ph.style.width = "390px"; ph.style.margin = "0"; }
  var res = [];
  ["s", "m", "l", "xl", "xxl"].forEach(function(fs){
    if (fs) document.documentElement.setAttribute("data-fs", fs);
    var ph2 = document.querySelector(".phone");
    var pr = ph2.getBoundingClientRect();
    var over = [];
    ph2.querySelectorAll("*").forEach(function(n){
      var r = n.getBoundingClientRect();
      if (anchoredToViewport(n, ph2)) return;
      if (r.width > 0 && r.right > pr.right + 1) {
        over.push((n.className && n.className.toString().slice(0, 28) || n.tagName) + "@" + Math.round(r.right - pr.left));
      }
    });
    res.push({ fs: fs, sw: ph2.scrollWidth, cw: ph2.clientWidth, over: over.slice(0, 4) });
  });
  var p = document.createElement("pre"); p.id = "ovf";
  p.textContent = "@@OVF@@" + JSON.stringify(res);
  document.body.appendChild(p);
}, 600);
</script>
"""


def main():
    bad = []
    httpd, port = shotsrv.start(WEB, PROBE)
    try:
        for page in PAGES:
            out = subprocess.run([
                EDGE, "--headless=new", "--disable-gpu", "--hide-scrollbars",
                "--virtual-time-budget=2500", "--window-size=520,900",
                "--dump-dom", "http://127.0.0.1:%d/%s" % (port, page),
            ], capture_output=True, timeout=90).stdout.decode("utf-8", "replace")
            m = re.search(r"@@OVF@@(\[.*?\])\s*</pre>", out, re.S)
            if not m:
                # 页面里没有 .phone（如登录页），跳过
                print(page, "skip")
                continue
            rows = json.loads(m.group(1).replace("&quot;", '"'))
            for row in rows:
                flag = row["sw"] > 391 or row["cw"] > 391 or row["over"]
                line = "%s [%s] scrollWidth=%d client=%d %s" % (
                    page, row["fs"], row["sw"], row["cw"], ",".join(row["over"]))
                print(("溢  " if flag else "ok  ") + line)
                if flag:
                    bad.append(line)
    finally:
        httpd.shutdown()
    print("\n合计溢出 %d 处（%d 页 × %d 档 = %d 组）"
          % (len(bad), len(PAGES), len(FS), len(PAGES) * len(FS)))


if __name__ == "__main__":
    main()
