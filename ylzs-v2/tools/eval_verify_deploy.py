#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""verify_deploy.py 的自测。

为什么单独测：这个脚本唯一的用处是「在部署前把旧包拦下来」。
如果它自己在旧包上判通过，那就等于给那次静默降版背书 —— 比没有脚本更糟。
所以每条判据都要有能把它判错的反例。

跑法：python tools/eval_verify_deploy.py
"""

import os
import re
import subprocess
import sys
import tarfile
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import verify_deploy as V  # noqa: E402

rows = []


def ck(name, cond, detail=""):
    rows.append((bool(cond), name, detail))


def make_pkg(path, version="aaaa1111  2026-12-10T00:00:00Z  web", pages=2, modules=1,
             extra=None, with_deploy=True):
    """造一个最小可用的包。version=None 表示故意不放 version.txt。

    with_deploy=False 是反例用：deploy/ 不在包里时，缺件判据必须报出来。
    """
    with tarfile.open(path, "w:gz") as tf:
        def add(name, data):
            b = data.encode("utf-8")
            ti = tarfile.TarInfo(name)
            ti.size = len(b)
            import io
            tf.addfile(ti, io.BytesIO(b))

        if version is not None:
            add("web/version.txt", version)
        add("v2api/main.py", "x=1")  # main.py 本身算一个模块
        for i in range(max(0, pages)):  # 要几个页面就放几个，不再漏掉第一个
            add(f"web/p{i}.html", "<html>")
        for i in range(max(0, modules - 1)):
            add(f"v2api/m{i}.py", "y=1")
        if with_deploy:
            add("deploy/deploy.sh", "#!/bin/bash\necho hi\n")
            add("deploy/https.sh", "#!/bin/bash\necho hi\n")
        for n, d in (extra or {}).items():
            add(n, d)
    return path


tmp = tempfile.mkdtemp(prefix="vdtest-")

# ---------- 一、读包内版本 ----------
good = make_pkg(os.path.join(tmp, "good.tar.gz"))
ck("能读出包内版本首字段", V.pkg_version(good) == "aaaa1111", V.pkg_version(good))

nover = make_pkg(os.path.join(tmp, "nover.tar.gz"), version=None)
ck("没有 version.txt 时返回 None（包不完整）", V.pkg_version(nover) is None, repr(V.pkg_version(nover)))

# 反证：如果实现改成「读到什么都算过」，这条会红
ck("版本不能混入时间戳", V.pkg_version(good) != "aaaa1111  2026-12-10T00:00:00Z  web", V.pkg_version(good))

# ---------- 二、包内计数 ----------
st = V.pkg_stats(good)
ck("页面数正确", st["pages"] == 2, st)
ck("模块数正确", st["modules"] == 1, st)
ck("无清库脚本时如实报没有", st["has_clear_demo"] is False, st)

withclear = make_pkg(os.path.join(tmp, "clear.tar.gz"),
                     extra={"v2api/_clear_demo.py": "print(1)", "v2api/.env": "A=1"})
st2 = V.pkg_stats(withclear)
ck("有清库脚本时能识别", st2["has_clear_demo"] is True, st2)
ck("有 .env 时能识别", st2["has_env"] is True, st2)

# ---------- 三、必需文件 ----------
ck("完整包不缺件", V.missing_required(good) == [], V.missing_required(good))
ck("能查出缺 version.txt", any("version.txt" in m for m in V.missing_required(nover)),
   V.missing_required(nover))

# 反证：deploy/ 不在包里时必须报缺件。
# 这条是防「打包规则被改回去」——脚本不随包走就又回到靠猜路径的状态。
nodeploy = make_pkg(os.path.join(tmp, "nodeploy.tar.gz"), with_deploy=False)
miss = V.missing_required(nodeploy)
ck("缺 deploy/deploy.sh 时能报出来", any("deploy/deploy.sh" in m for m in miss), miss)
ck("缺 deploy/https.sh 时能报出来", any("deploy/https.sh" in m for m in miss), miss)
ck("少了脚本的包不能算完整", V.missing_required(nodeploy) != [], miss)

# ---------- 四、判决逻辑（纯函数，直接喂数）----------
ok, _ = V.judge("pre", "new111", "old999")
ck("部署前：包新线上旧 → 放行", ok is True)

ok, say = V.judge("pre", "same11", "same11")
ck("部署前：包与线上同版 → 拦下（这是 12-10 那次的实际情形）", ok is False, say)

ok, say = V.judge("post", "new111", "new111")
ck("部署后：线上已等于包内版本 → 通过", ok is True, say)

ok, say = V.judge("post", "new111", "old999")
ck("部署后：线上没变 → 判不通过", ok is False, say)

ok, say = V.judge("post", "new111", "old999")
ck("不通过时必须说出原因（不能只报红）", "没生效" in say or "旧包" in say, say)

# 反证：包内版本缺失时，任何 stage 都不能放过
for stage in ("pre", "post", "auto"):
    ok, _ = V.judge(stage, None, "old999")
    ck(f"{stage}：包版本读不到 → 一律不通过", ok is False)

# 反证：线上取不到时不能当「通过」（这是最容易写错的方向）
for stage in ("pre", "post", "auto"):
    ok, _ = V.judge(stage, "new111", None)
    ck(f"{stage}：线上取不到 → 一律不通过", ok is False)

# 反证：auto 在两边相同时也应报「有待部署」
ok, say = V.judge("auto", "same11", "same11")
ck("auto：两边相同 → 不判为通过", ok is False, say)

# ---------- 五、真包实测（仓库里那只）----------
# 这里刻意不写死版本号与页面数：每打一次包它们都会变。
# 写死过一次 f3ac2e75/23/31，重新打包后这几条就全红 —— 红的是判据，不是包。
# 判据改成「格式对 + 不少于下限」，才能每次打包后仍然可信。
repo_pkg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "deploy", "ylzs-pkg.tar.gz")
if os.path.exists(repo_pkg):
    rv = V.pkg_version(repo_pkg)
    ck("仓库真包版本是 8 位十六进制", bool(rv) and re.fullmatch(r"[0-9a-f]{8}", rv or ""), rv)
    rs = V.pkg_stats(repo_pkg)
    ck("仓库真包页面不少于 22", rs["pages"] >= 22, rs)
    ck("仓库真包模块不少于 29", rs["modules"] >= 29, rs)
    ck("仓库真包含清库脚本", rs["has_clear_demo"] is True, rs)
    ck("仓库真包不缺必需件", V.missing_required(repo_pkg) == [], V.missing_required(repo_pkg))
    # 部署脚本必须随包走：13 次部署里 1 次就是因为它不在包里、
    # 我只能靠目录结构去猜路径，猜成了 /opt/ylzs/deploy.sh（那文件不存在）。
    names = V.pkg_names(repo_pkg)
    ck("仓库真包含 deploy/deploy.sh", "deploy/deploy.sh" in names,
       [n for n in names if n.startswith("deploy/")])
    ck("仓库真包含 deploy/https.sh", "deploy/https.sh" in names,
       [n for n in names if n.startswith("deploy/")])
else:
    ck("仓库真包存在", False, repo_pkg)

# ---------- 六、打包配置本身（源码断言）----------
# 为什么要测源码：这一组测的不是运行结果，是「配置有没有漏」。
# 版本号哈希只算了 web/backend/v2api，deploy/ 改了版本号不变 ——
# 结果就是两个内容不同的包共用一个版本号，正是 12-10 那次「看着部署了其实没换」的成因。
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
pack_src = open(os.path.join(ROOT, "deploy", "pack.sh"), encoding="utf-8").read()
ck("pack.sh 的版本哈希覆盖 deploy/*.sh（否则脚本改了版本号不变）",
   "deploy" in pack_src.split('VER="$(', 1)[-1].split("STAGE=", 1)[0],
   "VER 计算段里没出现 deploy")

dep_src = open(os.path.join(ROOT, "deploy", "deploy.sh"), encoding="utf-8").read()
# https.sh 原先是硬编码 /opt/https.sh。脚本跟着包落到 /opt/ylzs/deploy/ 之后，
# 那个硬编码就指向一个不存在的位置，而它包在 if 里 → 静默跳过 https 配置，
# 表现是「部署成功但手机打不开 https」，不报错。
ck("deploy.sh 不再硬编码 /opt/https.sh",
   "bash /opt/https.sh" not in dep_src and "-f /opt/https.sh" not in dep_src,
   [l for l in dep_src.splitlines() if "/opt/https.sh" in l][:2])
ck("deploy.sh 会找同目录的 https.sh",
   "https.sh" in dep_src and ("HTTPS_SH" in dep_src), "没有同目录查找逻辑")

for f in ("deploy.sh", "https.sh"):
    r = subprocess.run(["bash", "-n", os.path.join(ROOT, "deploy", f)], capture_output=True, text=True)
    ck(f"{f} 语法通过（bash -n）", r.returncode == 0, r.stderr[:120])

# 运行时验证：上面那条只证明源码里出现了 HTTPS_SH 这个变量，
# 证明不了它真的能定位到文件。这里把脚本头部（到 for 循环结束）截出来实跑，
# 看它指向哪里。改回硬编码 /opt/https.sh 的话，同目录那条会输出 none → 红。
_lines = dep_src.splitlines()
_head_end = None
_seen = False
for _i, _l in enumerate(_lines):
    if "for _cand in" in _l:
        _seen = True
    if _seen and _l.strip() == "done":
        _head_end = _i + 1
        break
ck("能从 deploy.sh 截出可执行的头部（找得到 for 循环的 done）", _head_end is not None, _head_end)

if _head_end:
    _probe = "\n".join(_lines[:_head_end]) + '\nprintf "%s" "${HTTPS_SH:-none}"\n'
    for label, with_https, want_end in (("同目录有 https.sh → 用它", True, "https.sh"),
                                        ("两处都没有 → 空", False, "none")):
        d = tempfile.mkdtemp(prefix="shprobe-")
        with open(os.path.join(d, "deploy.sh"), "w", encoding="utf-8") as fh:
            fh.write(_probe)
        if with_https:
            with open(os.path.join(d, "https.sh"), "w", encoding="utf-8") as fh:
                fh.write("#!/bin/bash\n")
        r = subprocess.run(["bash", os.path.join(d, "deploy.sh")], capture_output=True, text=True)
        got = (r.stdout or "").strip()
        ck(f"https.sh 定位：{label}", got.endswith(want_end) and r.returncode == 0,
           f"rc={r.returncode} out={got!r} err={r.stderr[:80]}")

# ---------- 六、退出码（决定能不能接在 shell 里）----------
# 用假线上地址必然取不到 → 应退出 1，不能是 0
r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_deploy.py"),
                    "--pkg", good, "--live", "http://127.0.0.1:9"],
                   capture_output=True, text=True)
ck("连不上线上时退出码为 1（不冒充通过）", r.returncode == 1, f"rc={r.returncode} out={r.stdout[:80]}")

r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "verify_deploy.py"),
                    "--pkg", os.path.join(tmp, "nope.tar.gz")],
                   capture_output=True, text=True)
ck("包不存在时退出码为 2（区分「读不了」与「判不过」）", r.returncode == 2, f"rc={r.returncode}")

# ---------- 汇总 ----------
bad = [r for r in rows if not r[0]]
for ok, name, detail in rows:
    if not ok:
        print(f"  FAIL | {name}" + (f"  → {detail}" if detail else ""))
if not bad:
    print("  全部通过（不打印逐条，只给数字）")
print(f"\n合计 {len(rows)} 项，失败 {len(bad)} 项")
sys.exit(1 if bad else 0)
