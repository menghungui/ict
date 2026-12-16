#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""建库建表 + 自检（在服务器上跑一次就够）

用法（服务器上）：
    cd /opt/ylzs && ./venv/bin/python /opt/ylzs/v2api/rds_setup.py

它做四件事：
    1. 读 /opt/ylzs/backend/.env 里的 RDS_HOST / RDS_PORT / RDS_USER / RDS_PASS / RDS_DB
    2. 先连到默认库，CREATE DATABASE IF NOT EXISTS（华为云 RDS 建实例时只有系统库）
    3. 在目标库里建 6 张表，表空就灌演示种子
    4. 打印每张表的行数，最后给一句「接下来该看哪」

失败一律说人话，不抛堆栈：老人不看这个，但你会看，所以错误信息要能直接对着改 .env。
"""

import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ENV_FILE = os.path.join(os.path.dirname(HERE), "backend", ".env")

KEYS = ("RDS_HOST", "RDS_PORT", "RDS_USER", "RDS_PASS", "RDS_DB")


def load_env(path):
    """和 maas.load_env 一样的简易解析：KEY=VALUE，忽略 # 注释，去首尾引号。"""
    if not os.path.exists(path):
        return {}
    out = {}
    with io.open(path, "r", encoding="utf-8", errors="ignore") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            v = v.strip().strip('"').strip("'")
            out[k.strip()] = v
    return out


def main():
    env = load_env(ENV_FILE)
    if not env:
        print("× 没找到 %s" % ENV_FILE)
        print("  先在服务器上把 RDS_* 五行写进这个文件，再跑一次。")
        return 2

    for k in ("RDS_HOST", "RDS_USER", "RDS_PASS"):
        if not env.get(k):
            print("× .env 里缺 %s" % k)
            print("  需要的五行：RDS_HOST / RDS_PORT / RDS_USER / RDS_PASS / RDS_DB")
            return 2

    for k in KEYS:
        if env.get(k):
            os.environ[k] = env[k]
    dbname = env.get("RDS_DB") or "ylzs"

    try:
        import pymysql
    except Exception:
        print("× 没装 pymysql。先跑：")
        print("  /opt/ylzs/venv/bin/pip install pymysql cryptography "
              "-i https://mirrors.huaweicloud.com/repository/pypi/simple")
        return 3

    host = env["RDS_HOST"]
    port = int(env.get("RDS_PORT") or 3306)
    print("连 %s:%s …" % (host, port))

    # ① 建库（先连默认库 mysql，华为云实例一定有）
    try:
        c = pymysql.connect(host=host, port=port, user=env["RDS_USER"],
                            password=env["RDS_PASS"], database="mysql",
                            charset="utf8mb4", connect_timeout=6, autocommit=True)
        with c.cursor() as cur:
            cur.execute("CREATE DATABASE IF NOT EXISTS `%s` "
                        "DEFAULT CHARSET utf8mb4 COLLATE utf8mb4_general_ci" % dbname)
        c.close()
        print("✓ 库 %s 就绪" % dbname)
    except Exception as e:
        print("× 连不上或者没权限建库：%s" % e)
        print("  常见三种原因：")
        print("  ① 安全组没放行 3306（RDS 控制台 → 连接管理 → 安全组，要放 ECS 的内网 IP）")
        print("  ② 账号密码不对（RDS 控制台重置密码后，.env 要跟着改）")
        print("  ③ 用的是公网地址但实例没开公网（内网地址只能在同 VPC 的 ECS 上用）")
        return 4

    # ② 建表 + 种子
    sys.path.insert(0, HERE)
    import db
    db.init()
    if not db.available():
        print("× 表没建起来，看上面的报错")
        return 5

    # ③ 数一遍
    import pymysql as pm
    c = pm.connect(host=host, port=port, user=env["RDS_USER"],
                   password=env["RDS_PASS"], database=dbname, charset="utf8mb4")
    print("✓ 建表完成：")
    with c.cursor() as cur:
        for t in ("posts", "replies", "flags", "feedback", "ups", "views"):
            cur.execute("SELECT COUNT(*) FROM `%s`" % t)
            print("    %-9s %d 行" % (t, cur.fetchone()[0]))
    c.close()

    print("")
    print("接下来做两件事：")
    print("  1. 重启新版服务：systemctl restart ylzs-v2")
    print("  2. 打开 http://<你的公网IP>/api/v2/health 看 community_store:"
          " 是不是 \"backend\": \"mysql\"")
    print("     如果是 json，说明服务没读到新的 .env 或者连不上，把那段贴给我。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
