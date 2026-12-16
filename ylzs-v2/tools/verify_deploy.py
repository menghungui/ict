#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""部署前后核验：包里是哪一版、线上是哪一版、这两个对不对得上。

为什么要有它
-----------
deploy.sh 拿到一个「完整但过期」的包时，日志会一路绿：包自检通过、
解压通过、版本核对也通过（因为旧包的包内版本和新旧线上版本恰好一致），
最后报「完成」。线上一点没变，也没有任何报错。

2026-12-10 那次「已部署但线上仍是 12-09 版本」就是这么发生的 ——
跑的是 /opt/ylzs-pkg.tar.gz 里 12-09 那个旧包（762561 字节）。

这个脚本把「包内版本」和「线上版本」摆在一起比，让这件事在跑部署之前
就暴露出来，而不是部署完靠眼睛发现。

用法
----
    python tools/verify_deploy.py --pkg deploy/ylzs-pkg.tar.gz
        不指定 stage 时：两边都报，给一句总判决

    python tools/verify_deploy.py --pkg ... --stage pre
        部署前：包里版本必须和线上不同，否则这个包白跑

    python tools/verify_deploy.py --pkg ... --stage post
        部署后：线上版本必须等于包里版本，否则部署没生效

    python tools/verify_deploy.py --pkg ... --live http://1.2.3.4
        换线上地址（默认 http://YOUR_SERVER_HOST）

退出码：0 = 判决通过；1 = 判决不通过（原因打在屏幕上）；2 = 参数或读包失败
"""

import argparse
import sys
import tarfile
import urllib.error
import urllib.request

DEFAULT_LIVE = "http://YOUR_SERVER_HOST"

# 包里必须有的东西。少一样就说明这个包不是完整的一份，不能拿去部署。
# deploy/ 两个脚本是 2026-12-11 才进包的：以前不在包里，服务器上那份是手工传的，
# 位置和版本都不确定 —— 那天我按本地目录结构猜成 /opt/ylzs/deploy.sh，实际不存在。
# 进包之后路径固定成 /opt/ylzs/deploy/，不用再猜；这里也把它列为必需件，
# 以后谁改了打包规则漏掉它，读包时就会直接报出来。
REQUIRED = [
    ("web/version.txt", "版本文件"),
    ("v2api/main.py", "后端主程序"),
    ("deploy/deploy.sh", "部署脚本"),
    ("deploy/https.sh", "证书与站点配置脚本"),
]


def _member(tf, name):
    """按名字取包内成员，兼容 ./web/... 这种带前缀的写法。"""
    for cand in (name, "./" + name):
        try:
            return tf.extractfile(cand)
        except KeyError:
            continue
    return None


def pkg_version(pkg):
    """读包内 web/version.txt 首字段。读不到返回 None —— 那说明包不完整。"""
    with tarfile.open(pkg, "r:gz") as tf:
        f = _member(tf, "web/version.txt")
        if f is None:
            return None
        parts = f.read().decode("utf-8", "ignore").strip().split()
    return parts[0] if parts else None


def pkg_stats(pkg):
    """包内关键计数，用来判断「这份包是新打的还是旧的」。"""
    with tarfile.open(pkg, "r:gz") as tf:
        names = tf.getnames()
    pages = [n for n in names if n.startswith("web/") and n.endswith(".html")]
    mods = [n for n in names if n.startswith("v2api/") and n.endswith(".py")]
    return {
        "pages": len(pages),
        "modules": len(mods),
        "has_clear_demo": any(n.endswith("v2api/_clear_demo.py") for n in names),
        # .env 的实际路径是 backend/.env（2026-12-10 核过），
        # 不能再写死 v2api/.env —— 那样会误报「没有配置文件」。
        "has_env": any(n.endswith("/.env") or n == ".env" for n in names),
        "has_deploy_sh": any(n.endswith("deploy/deploy.sh") for n in names),
    }


def pkg_names(pkg):
    """包内全部文件路径（去掉 ./ 前缀），给断言查具体文件用。"""
    with tarfile.open(pkg, "r:gz") as tf:
        return {n[2:] if n.startswith("./") else n for n in tf.getnames()}


def missing_required(pkg):
    """包里缺哪些必需文件。"""
    with tarfile.open(pkg, "r:gz") as tf:
        names = set(tf.getnames()) | {"." + n for n in tf.getnames()}
    return [f"{p}（{why}）" for p, why in REQUIRED if p not in names]


def live_version(base, timeout=12):
    """取线上 /version.txt 首字段。取不到返回 None。"""
    url = base.rstrip("/") + "/version.txt"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            body = r.read().decode("utf-8", "ignore")
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError):
        return None
    parts = body.strip().split()
    return parts[0] if parts else None


def judge(stage, pkg_ver, live_ver):
    """返回 (是否通过, 一句话结论)。纯函数，方便单测。"""
    if not pkg_ver:
        return False, "包内读不到 web/version.txt —— 包不完整，多半只传了一半，不能用于部署"
    if live_ver is None:
        return False, "取不到线上 /version.txt —— 连不上或域名指向不对，无法判断版本"

    if stage == "pre":
        if pkg_ver == live_ver:
            return False, (
                f"包里是 {pkg_ver}，线上也是 {pkg_ver} —— 同一个包，跑部署不会让线上变样。"
                "要部署先确认包是本轮新打的。"
            )
        return True, f"包里是 {pkg_ver}，线上是 {live_ver}，部署后应该变成 {pkg_ver}"

    if stage == "post":
        if pkg_ver != live_ver:
            return False, (
                f"线上仍是 {live_ver}，包里是 {pkg_ver} —— 部署没生效。"
                "常见原因：deploy.sh 没带包路径，用了默认的 /opt/ylzs-pkg.tar.gz 旧包。"
            )
        return True, f"线上已是 {pkg_ver}，与包一致"

    # 不指定 stage：只给事实对比，不给单边判决
    if pkg_ver == live_ver:
        return False, f"包与线上同为 {pkg_ver} —— 如果是部署前，这个包白跑；如果是部署后，说明已经生效"
    return True, f"包是 {pkg_ver}，线上是 {live_ver} —— 有待部署，或部署尚未生效"


def main(argv=None):
    ap = argparse.ArgumentParser(description="部署前后核验包版本与线上版本")
    ap.add_argument("--pkg", required=True, help="本地包路径，如 deploy/ylzs-pkg.tar.gz")
    ap.add_argument("--live", default=DEFAULT_LIVE, help="线上地址")
    ap.add_argument("--stage", choices=["pre", "post"], help="pre=部署前判，post=部署后判")
    args = ap.parse_args(argv)

    try:
        ver = pkg_version(args.pkg)
        stats = pkg_stats(args.pkg)
        miss = missing_required(args.pkg)
    except (tarfile.TarError, OSError) as e:
        print(f"读包失败：{e}")
        return 2

    lv = live_version(args.live)

    print("=" * 58)
    print(f"本地包  {args.pkg}")
    print(f"  包内版本   {ver or '（读不到，包不完整）'}")
    print(f"  页面       {stats['pages']} 个")
    print(f"  v2 模块    {stats['modules']} 个")
    print(f"  清库脚本   {'有' if stats['has_clear_demo'] else '没有'}")
    print(f"  配置文件   {'有' if stats['has_env'] else '没有'}")
    if miss:
        print(f"  缺必需件   {'、'.join(miss)}")
    print(f"线上 {args.live}")
    print(f"  线上版本   {lv if lv else '（取不到）'}")
    print("=" * 58)

    ok, say = judge(args.stage or "auto", ver, lv)
    print(("通过｜" if ok else "不通过｜") + say)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
