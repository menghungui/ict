#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""清掉线上库里的演示帖（2026-12-10）。

为什么需要它：用户要「从零开始录演示视频」，线上 RDS 里还留着 10 条种子帖
（李桂兰的猫、王秀英的楼上……）和一条编造的义诊公告。这些话术留着，
第一屏就不是「空社区」，录出来跟本地对不上。

为什么不直接用 mysql 命令：服务器是 Ubuntu 22.04 最小镜像，没有 mysql 客户端
（`apt install mysql-client-core-8.0` 才能装）。而这个服务本来就用 pymysql 连 RDS，
venv 里现成有，不必为删几条数据改服务器环境。

安全：默认只数不删。加 --yes 才真删。删的是帖子相关五张表，
feedback / complaint / notify_log 不动 —— 万一上面有真实反馈，宁可留着。

用法（服务器上，root）：
    /opt/ylzs/venv/bin/python /opt/ylzs/v2api/_clear_demo.py          # 只看有多少
    /opt/ylzs/venv/bin/python /opt/ylzs/v2api/_clear_demo.py --yes    # 真删
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))

# 与帖子相关的五张表。顺序上先清子表，最后清主表。
TABLES = ("replies", "ups", "views", "flags", "posts")


def load_env(path):
    env = {}
    if not os.path.exists(path):
        return env
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def main():
    env = load_env(os.path.join(HERE, ".env"))
    # .env 里没有就退回进程环境变量（systemd 有时用 Environment= 注入）
    host = env.get("RDS_HOST") or os.environ.get("RDS_HOST", "")
    user = env.get("RDS_USER") or os.environ.get("RDS_USER", "")
    pwd = env.get("RDS_PASS") or os.environ.get("RDS_PASS", "")
    db = env.get("RDS_DB") or os.environ.get("RDS_DB", "ylzs")

    if not host or not user or not pwd:
        print("找不到 RDS 连接配置。")
        print("先看一眼：grep RDS_ %s" % os.path.join(HERE, ".env"))
        print("（如果这个文件不存在，说明线上走的是本地 json，不是 MySQL —— 那就别删库，"
              "直接重启服务即可，v2api/data 里是空的。）")
        return 2

    print("连 %s / 库 %s / 用户 %s（密码不显示）" % (host, db, user))

    try:
        import pymysql
    except ImportError:
        print("这台机器的 python 没有 pymysql，用 /opt/ylzs/venv/bin/python 跑这个脚本。")
        return 2

    conn = pymysql.connect(host=host, user=user, password=pwd, database=db,
                           charset="utf8mb4", autocommit=True, connect_timeout=5)
    cur = conn.cursor()

    print("\n---- 现在有多少 ----")
    counts = {}
    for t in TABLES:
        try:
            cur.execute("select count(*) from `%s`" % t)
            counts[t] = cur.fetchone()[0]
            print("  %-9s %d 行" % (t, counts[t]))
        except Exception as e:
            print("  %-9s 读不到（%s）" % (t, str(e)[:60]))
            counts[t] = None

    if counts.get("posts"):
        print("\n---- 帖子前 20 条 ----")
        try:
            cur.execute("select id, nickname, left(text, 30) from posts order by id limit 20")
            for r in cur.fetchall():
                print("  id=%-5s %-10s %s" % (r[0], str(r[1])[:10], str(r[2])))
        except Exception as e:
            print("  列名对不上，跳过明细：%s" % str(e)[:60])

    if "--yes" not in sys.argv:
        print("\n以上只是查看。确认这些都要删掉，再加 --yes 跑一次：")
        print("    /opt/ylzs/venv/bin/python %s --yes" % os.path.abspath(__file__))
        return 0

    print("\n---- 开始删 ----")
    for t in TABLES:
        try:
            cur.execute("delete from `%s`" % t)
            print("  %-9s 删了 %d 行" % (t, cur.rowcount))
        except Exception as e:
            print("  %-9s 删除失败：%s" % (t, str(e)[:70]))

    print("\n---- 删完再数一遍 ----")
    for t in TABLES:
        try:
            cur.execute("select count(*) from `%s`" % t)
            n = cur.fetchone()[0]
            print("  %-9s %d 行 %s" % (t, n, "  ← 还有残留" if n else ""))
        except Exception as e:
            print("  %-9s 读不到（%s）" % (t, str(e)[:50]))
    conn.close()
    print("\n完了。现在 curl 一下线上 feed 确认：")
    print("    curl -s http://127.0.0.1/api/v2/feed?level=community")
    return 0


if __name__ == "__main__":
    sys.exit(main())
