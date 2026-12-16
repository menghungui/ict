# -*- coding: utf-8 -*-
"""生成社区页演示数据：直接调用 feed.build_feed，前端只负责渲染。

三档各生成一个 JSON（community / city / nation），页面切换时换文件加载。
不把排序逻辑用 JS 重写一遍——重写必然与 Python 版本漂移，演示就不等于真实算法了。
"""

import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
ALGO = os.path.abspath(os.path.join(HERE, "..", "..", "algo"))
sys.path.insert(0, ALGO)

from feed import build_feed  # noqa: E402

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")

VIEWER = {
    "province": "河南省",
    "city": "郑州市",
    "district": "金水区",
    "community": "幸福里",
}

# (id, 昵称, 内容, 类型, 回应数, 几小时前, 城市, 区, 小区)
RAW = [
    (1, "张阿姨", "家里灯泡坏了，够不着，谁家有梯子借我用用", "help", 0, 2,
     "郑州市", "金水区", "幸福里"),
    (2, "王大爷", "早上在小区门口捡到一串钥匙，谁丢的到门房找我", "chat", 1, 5,
     "郑州市", "金水区", "幸福里"),
    (3, "社区通知", "周三上午九点，活动室有书法课，愿意来的到楼下登记", "notice", 0, 6,
     "郑州市", "金水区", "幸福里二期"),
    (4, "李叔", "降压药哪种副作用小些，我吃了老咳嗽", "chat", 2, 3,
     "郑州市", "二七区", "建设路小区"),
    (5, "社区通知", "周五上午社区医院来量血压，免费，带上医保卡", "notice", 0, 10,
     "郑州市", "中原区", "棉纺路小区"),
    (6, "刘阿姨", "谁会修收音机，我这台突然没声了", "help", 2, 20,
     "郑州市", "管城区", "商城路小区"),
    (7, "陈叔", "今天孙子考了满分，一家人高兴坏了", "chat", 1, 1,
     "洛阳市", "西工区", "涧西小区"),
    (8, "社区通知", "下周二老年大学开始报名，有书法和合唱", "notice", 0, 8,
     "开封市", "鼓楼区", "宋城小区"),
    (9, "赵阿姨", "谁知道哪儿买血糖试纸便宜些", "help", 0, 4,
     "南阳市", "宛城区", "白河小区"),
    (10, "老孙", "这边公园修得真好，早上遛弯的人多", "chat", 0, 30,
     "北京市", "朝阳区", "团结湖小区"),
]


def build_posts(now):
    posts = []
    for pid, nick, text, kind, replies, hours, city, district, community in RAW:
        posts.append({
            "id": pid,
            "nickname": nick,
            "text": text,
            "kind": kind,
            "replies": replies,
            "region": {"city": city, "district": district, "community": community},
            "created_at": (now - timedelta(hours=hours)).isoformat(timespec="seconds"),
        })
    return posts


def main():
    now = datetime.now(timezone.utc)
    posts = build_posts(now)
    for level in ("community", "city", "nation"):
        data = build_feed(posts, VIEWER, level, now=now)
        data["viewer_region"] = VIEWER
        data["generated_at"] = now.isoformat(timespec="seconds")
        path = os.path.join(HERE, f"{level}.json")
        with io.open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False, indent=2)
        print(f"{level}.json  {data['total']} 条  fallback={data['fallback']}  "
              f"notice={data['notice'] or '（无）'}")


if __name__ == "__main__":
    main()
