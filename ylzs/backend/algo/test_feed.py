# -*- coding: utf-8 -*-
"""feed 模块测试：地域判定、排序、补量、文案。"""

import unittest
from datetime import datetime, timedelta, timezone

from feed import build_feed, score_post, LEVELS

NOW = datetime(2026, 11, 9, 10, 0, tzinfo=timezone.utc)

VIEWER = {"province": "河南省", "city": "郑州市", "district": "金水区", "community": "幸福里"}


def post(pid, kind="chat", hours_ago=1.0, replies=0, community="幸福里", city="郑州市",
         district="金水区", text="一句话"):
    return {
        "id": pid,
        "nickname": f"用户{pid}",
        "text": text,
        "kind": kind,
        "replies": replies,
        "region": {"city": city, "district": district, "community": community},
        "created_at": (NOW - timedelta(hours=hours_ago)).isoformat(),
    }


class RegionLevelTests(unittest.TestCase):
    def test_same_community_is_community_level(self):
        result = build_feed([post(1)], VIEWER, "nation", now=NOW)
        self.assertEqual(result["posts"][0]["level"], "community")

    def test_same_city_is_city_level(self):
        result = build_feed([post(1, community="别的院")], VIEWER, "nation", now=NOW)
        self.assertEqual(result["posts"][0]["level"], "city")

    def test_other_city_is_nation_level(self):
        result = build_feed(
            [post(1, community="别的院", city="洛阳市", district="西工区")],
            VIEWER, "nation", now=NOW,
        )
        self.assertEqual(result["posts"][0]["level"], "nation")

    def test_region_label_community_shows_name(self):
        result = build_feed([post(1)], VIEWER, "community", now=NOW)
        self.assertEqual(result["posts"][0]["region_label"], "幸福里")

    def test_region_label_city_shows_city_and_district(self):
        result = build_feed([post(1, community="别的院")], VIEWER, "city", now=NOW)
        self.assertIn("郑州市", result["posts"][0]["region_label"])


class VisibilityTests(unittest.TestCase):
    def test_community_level_hides_city_posts(self):
        posts = [post(1), post(2, community="别的院")]
        result = build_feed(posts, VIEWER, "community", now=NOW, min_items=0)
        ids = [p["id"] for p in result["posts"]]
        self.assertEqual(ids, [1])

    def test_city_level_includes_community_posts(self):
        posts = [post(1), post(2, community="别的院")]
        result = build_feed(posts, VIEWER, "city", now=NOW, min_items=0)
        ids = [p["id"] for p in result["posts"]]
        self.assertEqual(sorted(ids), [1, 2])

    def test_nation_level_includes_everything(self):
        posts = [post(1), post(2, community="别的院"), post(3, city="洛阳市", community="某院")]
        result = build_feed(posts, VIEWER, "nation", now=NOW, min_items=0)
        self.assertEqual(len(result["posts"]), 3)


class OrderingTests(unittest.TestCase):
    def test_nearby_post_beats_far_post_of_same_age(self):
        near = post(1, hours_ago=2)
        far = post(2, hours_ago=2, city="洛阳市", community="某院")
        result = build_feed([far, near], VIEWER, "nation", now=NOW, min_items=0)
        self.assertEqual(result["posts"][0]["id"], 1)

    def test_fresh_beats_stale_within_same_region(self):
        fresh = post(1, hours_ago=1)
        stale = post(2, hours_ago=80)
        result = build_feed([stale, fresh], VIEWER, "community", now=NOW, min_items=0)
        self.assertEqual(result["posts"][0]["id"], 1)

    def test_unanswered_help_floats_up(self):
        chat = post(1, kind="chat", hours_ago=1)
        help_post = post(2, kind="help", hours_ago=6, replies=0)
        result = build_feed([chat, help_post], VIEWER, "community", now=NOW, min_items=0)
        self.assertEqual(result["posts"][0]["id"], 2)

    def test_answered_help_loses_boost(self):
        chat = post(1, kind="chat", hours_ago=1)
        help_post = post(2, kind="help", hours_ago=1, replies=3)
        result = build_feed([chat, help_post], VIEWER, "community", now=NOW, min_items=0)
        self.assertEqual(result["posts"][0]["id"], 1)

    def test_score_decays_after_72_hours(self):
        young = post(1, hours_ago=10)
        old = post(2, hours_ago=100)
        self.assertGreater(
            score_post(young, VIEWER, NOW), score_post(old, VIEWER, NOW)
        )

    def test_missing_created_at_does_not_crash(self):
        broken = post(1)
        broken.pop("created_at")
        result = build_feed([broken], VIEWER, "community", now=NOW, min_items=0)
        self.assertEqual(len(result["posts"]), 1)


class FallbackTests(unittest.TestCase):
    def test_empty_community_falls_back_to_city(self):
        posts = [post(i, community="别的院") for i in range(6)]
        result = build_feed(posts, VIEWER, "community", now=NOW)
        self.assertTrue(result["fallback"])
        self.assertEqual(result["effective_level"], "city")
        self.assertIn("本小区今天还没有新消息", result["notice"])
        self.assertIn("全市", result["notice"])

    def test_community_and_city_empty_falls_back_to_nation(self):
        posts = [post(i, city="洛阳市", community="某院") for i in range(6)]
        result = build_feed(posts, VIEWER, "community", now=NOW)
        self.assertEqual(result["effective_level"], "nation")
        self.assertIn("本小区和全市", result["notice"])

    def test_enough_local_posts_no_fallback(self):
        posts = [post(i) for i in range(6)]
        result = build_feed(posts, VIEWER, "community", now=NOW)
        self.assertFalse(result["fallback"])
        self.assertEqual(result["notice"], "")

    def test_nation_level_never_falls_back(self):
        posts = [post(1)]
        result = build_feed(posts, VIEWER, "nation", now=NOW)
        self.assertFalse(result["fallback"])
        self.assertEqual(result["effective_level"], "nation")

    def test_completely_empty_feed_returns_empty_list(self):
        result = build_feed([], VIEWER, "community", now=NOW)
        self.assertEqual(result["posts"], [])
        self.assertFalse(result["fallback"])
        self.assertEqual(result["notice"], "")

    def test_filled_from_records_levels(self):
        posts = [post(i, community="别的院") for i in range(6)]
        result = build_feed(posts, VIEWER, "community", now=NOW)
        self.assertIn("city", result["filled_from"])

    def test_partial_local_posts_say_not_many(self):
        posts = [post(1), post(2)] + [post(i + 10, community="别的院") for i in range(6)]
        result = build_feed(posts, VIEWER, "community", now=NOW)
        self.assertTrue(result["fallback"])
        self.assertIn("消息不多", result["notice"])
        self.assertNotIn("还没有新消息", result["notice"])


class RobustnessTests(unittest.TestCase):
    def test_invalid_level_defaults_to_community(self):
        result = build_feed([post(1)], VIEWER, "galaxy", now=NOW)
        self.assertEqual(result["requested_level"], "community")

    def test_posts_is_not_a_list(self):
        result = build_feed(None, VIEWER, "community", now=NOW)
        self.assertEqual(result["posts"], [])

    def test_non_dict_entries_skipped(self):
        result = build_feed([post(1), "垃圾", None], VIEWER, "community", now=NOW)
        self.assertEqual(len(result["posts"]), 1)

    def test_naive_now_accepted(self):
        naive = datetime(2026, 11, 9, 10, 0)
        result = build_feed([post(1)], VIEWER, "community", now=naive)
        self.assertEqual(len(result["posts"]), 1)

    def test_missing_region_keys_do_not_crash(self):
        item = post(1)
        item["region"] = {}
        result = build_feed([item], VIEWER, "nation", now=NOW)
        self.assertEqual(result["posts"][0]["level"], "nation")

    def test_empty_viewer_region_puts_all_in_nation(self):
        result = build_feed([post(1)], {}, "nation", now=NOW)
        self.assertEqual(result["posts"][0]["level"], "nation")


if __name__ == "__main__":
    unittest.main()
