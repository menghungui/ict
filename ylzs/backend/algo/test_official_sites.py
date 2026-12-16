"""官网白名单的锁。

这些测试不是测「匹配得准不准」，是锁住四条不能退让的性质：
1. 白名单里的每一条都必须是 https/http 的绝对地址，且不能是短链或第三方平台；
2. 没收录的机构必须返回 None —— 绝不能退回「猜一个」；
3. 纯数字别名不许脱离医疗语境命中（「301 路车」不是医院）；
4. 一个别名只能指向一家 —— 泛称（儿童医院/人民医院）和撞车简称一律不许进表。
"""

import unittest
from collections import Counter

import official_hospitals as nhc
import official_sites as os_sites


class WhitelistShapeTests(unittest.TestCase):
    def test_every_entry_has_source(self):
        for item in os_sites.all_sites():
            self.assertIn("source", item, item.get("name"))
            self.assertTrue(item["source"].strip(), item.get("name"))

    def test_every_url_is_absolute_http(self):
        for item in os_sites.all_sites():
            url = item["url"]
            self.assertTrue(
                url.startswith("https://") or url.startswith("http://"),
                "%s 不是绝对地址：%s" % (item["name"], url),
            )

    def test_no_short_link_or_third_party_platform(self):
        """短链和白名单外的第三方代办平台一律不许出现。"""
        banned = ("t.cn", "dwz.cn", "url.cn", "bit.ly", "sohu.com", "hao123",
                  "guahao.com", "haodf.com", "dxy.com", "xywy.com", "39.net")
        for item in os_sites.all_sites():
            for host in banned:
                self.assertNotIn(host, item["url"], item["name"])

    def test_domains_match_their_source(self):
        """域名要能对上出处，不能是「看着像」的站。

        医保只能是 nhsa.gov.cn，社保只能是 12333.gov.cn —— 这两条是国家
        机关自己公开声明的域名规则，写错就是把老人送到仿冒站。
        """
        by_name = {item["name"]: item for item in os_sites.all_sites()}
        self.assertIn("nhsa.gov.cn", by_name["国家医保服务平台"]["url"])
        self.assertIn("12333.gov.cn", by_name["国家社会保险公共服务平台"]["url"])
        self.assertIn("301hospital.com.cn", by_name["中国人民解放军总医院（301医院）"]["url"])

    def test_no_duplicate_host(self):
        hosts = Counter(os_sites._host(i["url"]) for i in os_sites.SITES)
        dup = [h for h, c in hosts.items() if c > 1]
        self.assertEqual(dup, [], "同一家医院出现两次：%s" % dup)


class AliasSafetyTests(unittest.TestCase):
    BARE_GENERIC = ("儿童医院", "人民医院", "中心医院", "中医院", "妇幼保健院",
                    "第一医院", "附属医院", "职工医院")

    def test_no_bare_generic_alias(self):
        """泛称单独出现时不许命中任何一家。

        名单里 39 家叫「XX儿童医院」、50 家叫「XX人民医院」。把泛称当键，
        等于随机把老人送到另一个城市。
        """
        for item in os_sites.SITES:
            for key in item["keys"]:
                self.assertNotIn(key, self.BARE_GENERIC, item["name"])

    def test_alias_points_to_single_hospital(self):
        """一个别名只能指向一家 —— 撞车时宁可丢掉这个别名。"""
        owner = {}
        for item in os_sites.SITES:
            for key in item["keys"]:
                owner.setdefault(key, set()).add(os_sites._host(item["url"]))
        clash = {k: v for k, v in owner.items() if len(v) > 1}
        self.assertEqual(clash, {}, "别名指向多家：%s" % clash)

    def test_bare_generic_does_not_resolve(self):
        for said in ("儿童医院怎么挂号", "人民医院几点开门", "中心医院在哪", "中医院能看腰吗"):
            self.assertIsNone(os_sites.find_site(said), said)


class NhcListTests(unittest.TestCase):
    def test_list_is_loaded(self):
        """名单有 256 家带网址，加上手工条目应显著超过 250。"""
        self.assertGreaterEqual(len(os_sites.SITES), 250)

    def test_list_entries_carry_source(self):
        for item in os_sites.SITES:
            if item["kind"] != "hospital":
                continue
            self.assertTrue(item["source"].strip(), item["name"])

    def test_list_sample_resolves(self):
        """抽查几家人尽皆知的，老人会用简称说。"""
        cases = {
            "我要挂四川大学华西医院的号": "四川大学华西医院",
            "想约湘雅二医院": "中南大学湘雅二医院",
            "西京医院怎么挂号": "空军军医大学西京医院",
            "天津儿童医院在哪": "天津市儿童医院",
            "天津大学儿童医院": "天津市儿童医院",
        }
        for said, expect in cases.items():
            site = os_sites.find_site(said)
            self.assertIsNotNone(site, said)
            self.assertEqual(site["name"], expect, said)

    def test_data_file_shape(self):
        for keys, addr, url in nhc.HOSPITALS:
            self.assertIsInstance(keys, tuple)
            self.assertTrue(keys and all(keys), keys)
            self.assertTrue(url.startswith("http"), url)


class FindSiteTests(unittest.TestCase):
    def test_301_spoken_variants(self):
        """老人不会说「中国人民解放军总医院」，只会说这几种。"""
        for said in ("我要挂号北京解放军医院", "301医院怎么走", "帮我约解放军总医院", "军总能挂号吗"):
            site = os_sites.find_site(said)
            self.assertIsNotNone(site, said)
            self.assertEqual(site["name"], "中国人民解放军总医院（301医院）", said)

    def test_unknown_hospital_returns_none(self):
        """没收录就是没收录 —— 不许猜，不许给第三方平台。"""
        for said in ("我要挂北京天坛医院的号", "挂个号", "我想看病", "帮我查一下社区医院"):
            self.assertIsNone(os_sites.find_site(said), said)

    def test_digit_alias_needs_medical_context(self):
        self.assertIsNone(os_sites.find_site("301路公交车几点"))
        self.assertIsNone(os_sites.find_site("999感冒灵在哪买"))
        self.assertIsNotNone(os_sites.find_site("帮我挂301医院的号"))

    def test_longest_alias_wins(self):
        site = os_sites.find_site("北京协和医院怎么挂号")
        self.assertEqual(site["name"], "北京协和医院")

    def test_bare_xiehe_defaults_to_beijing(self):
        """裸「协和」默认北京协和；福建协和要用全称，不能用撞车的简称。"""
        self.assertEqual(os_sites.find_site("协和医院怎么挂号")["name"], "北京协和医院")
        self.assertEqual(
            os_sites.find_site("福建医科大学附属协和医院怎么走")["name"],
            "福建医科大学附属协和医院",
        )


class FindPortalTests(unittest.TestCase):
    def test_medical_insurance(self):
        site = os_sites.find_portal("我医保卡里没钱了")
        self.assertEqual(site["name"], "国家医保服务平台")

    def test_social_security(self):
        site = os_sites.find_portal("想查一下社保缴费")
        self.assertEqual(site["name"], "国家社会保险公共服务平台")

    def test_beijing_register_portal_is_official(self):
        site = os_sites.find_portal("我在北京想挂号")
        self.assertEqual(site["name"], "北京市预约挂号统一平台")
        self.assertIn("114yygh.com", site["url"])

    def test_shanghai_register_portal(self):
        site = os_sites.find_portal("上海怎么挂号")
        self.assertEqual(site["name"], "上海市级医院医联预约平台")
        self.assertIn("shdc.org.cn", site["url"])

    def test_city_portal_needs_city(self):
        """没说城市时不许给某个城市的平台 —— 成都老人会填到北京的系统里。"""
        self.assertIsNone(os_sites.find_portal("我想挂号"))
        self.assertIsNone(os_sites.find_portal("帮我约个号"))

    def test_nothing_matched(self):
        self.assertIsNone(os_sites.find_portal("今天天气不错"))


if __name__ == "__main__":
    unittest.main()
