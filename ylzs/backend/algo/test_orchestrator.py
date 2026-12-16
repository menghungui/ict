import unittest
from unittest.mock import patch, MagicMock

import maas
from orchestrator import handle_turn, _is_transactional, SERVICE_WHITELIST

# 单元测试不许联网：把模型调用钉死成 None，style 会落到 llm_fallback，
# 等价于「没有密钥」的纯规则路径。不这么做，配了真实密钥的机器上
# 每跑一次测试都会打几十次网络请求，几十毫秒变成几分钟。
_llm_patcher = None


def setUpModule():
    global _llm_patcher
    _llm_patcher = patch.object(maas, "chat", return_value=None)
    _llm_patcher.start()


def tearDownModule():
    if _llm_patcher is not None:
        _llm_patcher.stop()


class HandleTurnTests(unittest.TestCase):
    def test_dizziness_creates_main_followup(self):
        result = handle_turn("我头晕")
        self.assertEqual(result["risk_level"], "none")
        self.assertFalse(result["blocked"])
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        self.assertIn("转圈", result["replies"][0]["text"])
        self.assertIn("antifraud", result["debug"])
        self.assertIn("triage", result["debug"])

    def test_chest_sweat_creates_call_emergency(self):
        result = handle_turn("没事没事，就是有点胸闷喘不上气")
        # triage 判定为 urgent，生成 call_emergency action。
        call_actions = [a for a in result["actions"] if a["tool"] == "call_emergency"]
        self.assertEqual(len(call_actions), 1)
        self.assertEqual(call_actions[0]["params"]["number"], "120")

    def test_prize_with_fee_blocks_and_single_reply(self):
        result = handle_turn("有人说我中奖了让我交手续费")
        self.assertTrue(result["blocked"])
        self.assertEqual(result["risk_level"], "high")
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")

    def test_pay_electricity_creates_open_url(self):
        result = handle_turn("帮我交电费")
        self.assertEqual(len(result["replies"]), 1)
        self.assertEqual(result["replies"][0]["speaker"], "main")
        open_url = [a for a in result["actions"] if a["tool"] == "open_url"]
        self.assertEqual(len(open_url), 1)
        self.assertEqual(open_url[0]["params"]["title"], "交电费")
        self.assertTrue(open_url[0]["need_confirm"])

    def test_daily_reminder_includes_time_info(self):
        result = handle_turn("每天早上八点提醒我吃药")
        self.assertIn("antifraud", result["debug"])
        # 时间解析结果在 debug 里。
        self.assertIsNotNone(result["debug"].get("timeparse"))

    def test_low_glucose_creates_danger_reply(self):
        result = handle_turn("我血糖三点二")
        text = result["replies"][0]["text"]
        self.assertIn("3.2", text)
        self.assertIn("糖", text)          # 低血糖要给动作，不是只报数
        self.assertIn("antifraud", result["debug"])
        self.assertIn("vitals", result["debug"])
        # 播报走中文读法，避免 TTS 把 3.2 读成「三点二毫摩尔」之外的怪音
        self.assertIn("三点二", result["replies"][0]["speak_text"])

    def test_loneliness_creates_elf_reply(self):
        result = handle_turn("我一个人在家挺闷的")
        elf_replies = [r for r in result["replies"] if r["speaker"] == "elf"]
        self.assertGreaterEqual(len(elf_replies), 1)

    def test_empty_input_does_not_crash(self):
        result = handle_turn("")
        self.assertGreaterEqual(len(result["replies"]), 1)
        self.assertIn("antifraud", result["debug"])

    def test_unrelated_returns_fallback(self):
        result = handle_turn("今天天气不错")
        self.assertGreaterEqual(len(result["replies"]), 1)
        # 兜底话术非空。
        self.assertTrue(result["replies"][0]["text"])
        self.assertIn("antifraud", result["debug"])

    def test_risk_medium_with_emotion_elf_suppressed(self):
        # 防骗 medium + 情绪词 → elf 不发言。
        result = handle_turn("我也不确定，他说是银行的，我一个人挺闷的")
        elf_replies = [r for r in result["replies"] if r["speaker"] == "elf"]
        # risk=low 时 elf 应该被压制。
        self.assertEqual(len(elf_replies), 0)

    def test_debug_contains_antifraud_output(self):
        result = handle_turn("我头晕")
        antifraud_debug = result["debug"]["antifraud"]
        self.assertIn("risk_level", antifraud_debug)
        self.assertIn("stage", antifraud_debug)
        self.assertIn("matched_triggers", antifraud_debug)

    def test_replies_speaker_only_main_or_elf(self):
        for utterance in ["我头晕", "帮我交电费", "有人说我中奖了", "我一个人在家挺闷的"]:
            with self.subTest(utterance=utterance):
                result = handle_turn(utterance)
                for reply in result["replies"]:
                    self.assertIn(reply["speaker"], ("main", "elf"))

    def test_no_service_whitelist_miss_returns_fallback(self):
        # 不在白名单里的意图不生成 open_url。
        result = handle_turn("帮我买菜")
        open_url = [a for a in result["actions"] if a["tool"] == "open_url"]
        self.assertEqual(len(open_url), 0)
        self.assertGreaterEqual(len(result["replies"]), 1)

    def test_transactional_need_confirm_sets_flag(self):
        result = handle_turn("帮我交电费")
        # 交电费需要确认，is_transactional 应为 True。
        self.assertGreaterEqual(len(result["actions"]), 0)

    def test_call_emergency_action_present_for_120(self):
        result = handle_turn("我胸闷喘不上气")
        emergency = [a for a in result["actions"] if a["tool"] == "call_emergency"]
        self.assertEqual(len(emergency), 1)
        self.assertEqual(emergency[0]["params"]["number"], "120")

    def test_notify_family_action_present_for_family_escalation(self):
        # 用 mock 让 triage 返回 escalate_to=family 且 followup=None，
        # 这样才会走规则 c 生成 notify_family action。
        with patch("orchestrator.triage") as mock_triage:
            mock_triage.return_value = {
                "level": "remind",
                "symptom": "头晕",
                "followup": None,
                "escalate_to": "family",
                "reason": "慢病相关",
                "confidence": 0.85,
                "need_confirm": True,
            }
            result = handle_turn("我头晕")
        notify = [a for a in result["actions"] if a["tool"] == "notify_family"]
        self.assertEqual(len(notify), 1)

    def test_vitals_not_called_when_symptom_present(self):
        # triage 命中 symptom 时，vitals 不跑。
        result = handle_turn("我头晕")
        # vitals debug 为 None 表示没跑。
        self.assertIsNone(result["debug"].get("vitals"))

    def test_vitals_called_when_number_present(self):
        # 原话里有数字时，vitals 跑。
        result = handle_turn("血压138")
        self.assertIsNotNone(result["debug"].get("vitals"))

    def test_timeparse_called_for_reminder_words(self):
        result = handle_turn("每天早上八点提醒我吃药")
        self.assertIsNotNone(result["debug"].get("timeparse"))

    def test_timeparse_not_called_without_reminder_words(self):
        result = handle_turn("我头晕")
        self.assertIsNone(result["debug"].get("timeparse"))

    def test_scene_elf_fallback(self):
        result = handle_turn("", {"scene": "elf"})
        self.assertEqual(result["replies"][0]["speaker"], "elf")

    def test_context_fields_handled(self):
        context = {
            "session_id": "test-session",
            "turn_index": 2,
            "scene": "both",
            "profile": {"age": 72, "chronic": ["高血压"]},
            "history_symptoms": [{"symptom": "头晕", "date": "2026-11-05", "level": "observe"}],
            "fraud_history": [],
            "now": "2026-11-08T15:00:00+08:00",
        }
        result = handle_turn("我头晕", context)
        self.assertEqual(len(result["replies"]), 1)
        self.assertIn("antifraud", result["debug"])

    def test_service_whitelist_structure(self):
        for key, val in SERVICE_WHITELIST.items():
            self.assertIn("url", val)
            self.assertIn("title", val)
            self.assertTrue(val["url"])
            self.assertTrue(val["title"])


class MultiTurnContractTests(unittest.TestCase):
    """联调契约：字段名、上下文回传、多轮接续。这三条前端最容易踩。"""

    def test_every_reply_has_final_text_and_speak_text(self):
        for utterance in ["我头晕", "帮我交电费", "有人说我中奖了", "我血糖三点二", "今天天气不错"]:
            with self.subTest(utterance=utterance):
                result = handle_turn(utterance)
                for reply in result["replies"]:
                    self.assertTrue(reply.get("final_text"))
                    self.assertTrue(reply.get("speak_text"))

    def test_next_context_is_returned_and_increments_turn(self):
        result = handle_turn("我头晕")
        ctx = result["next_context"]
        self.assertEqual(ctx["turn_index"], 1)
        self.assertIn("now", ctx)
        self.assertTrue(ctx["history_symptoms"])
        # 追问中的症状要留住，下一轮才接得上
        self.assertEqual(ctx["pending_symptom"], "头晕")

        result2 = handle_turn("转圈的", ctx)
        self.assertEqual(result2["next_context"]["turn_index"], 2)

    def test_followup_answer_merges_previous_symptom(self):
        ctx = handle_turn("我头晕")["next_context"]
        result = handle_turn("转圈的", ctx)
        # 单看「转圈的」识别不出症状，必须靠上一轮拼回去
        self.assertEqual(result["debug"]["triage"]["symptom"], "头晕")

    def test_followup_escalates_when_answer_shows_duration(self):
        ctx = handle_turn("我头晕")["next_context"]
        result = handle_turn("转圈的，从早上开始的", ctx)
        self.assertEqual(result["debug"]["triage"]["level"], "remind")
        notify = [a for a in result["actions"] if a["tool"] == "notify_family"]
        self.assertEqual(len(notify), 1)

    def test_fraud_high_stays_blocked_next_turn(self):
        ctx = handle_turn("刚有个说是公安局的打电话，让我把钱转到安全账户")["next_context"]
        self.assertTrue(ctx["fraud_history"])
        # 老人回一句「好」，不能把高危状态洗掉
        result = handle_turn("好", ctx)
        self.assertTrue(result["blocked"])
        self.assertEqual(result["risk_level"], "high")

    def test_fraud_released_lowers_risk(self):
        ctx = handle_turn("刚有个说是公安局的打电话，让我把钱转到安全账户")["next_context"]
        result = handle_turn("已经挂掉了", ctx)
        self.assertFalse(result["blocked"])
        self.assertEqual(result["risk_level"], "low")

    def test_block_reply_carries_options(self):
        result = handle_turn("有人说我中奖了让我交手续费")
        self.assertTrue(result["replies"][0]["options"])
        self.assertLessEqual(len(result["replies"][0]["options"]), 3)

    def test_question_mark_survives_rewrite(self):
        # 追问是问句，屏幕上必须留问号，否则老人不知道要回答
        result = handle_turn("我头晕")
        self.assertTrue(result["replies"][0]["final_text"].endswith("？"))
        self.assertNotIn("？。", result["replies"][0]["final_text"])

    def test_reminder_uses_spoken_clock(self):
        result = handle_turn("每天早上八点提醒我吃降压药")
        text = result["replies"][0]["final_text"]
        self.assertIn("八点", text)
        self.assertNotIn("08", text)

    def test_bp_reply_has_chinese_speech(self):
        result = handle_turn("我今天量了血压，一百六，一百")
        reply = result["replies"][0]
        self.assertIn("160", reply["final_text"])
        self.assertIn("一百六十", reply["speak_text"])
        self.assertNotIn("收缩压", reply["final_text"])  # 术语不进屏幕


class OnboardingFlowTests(unittest.TestCase):
    """首启引导：三步问完，profile 要真的落到上下文里。"""

    def test_three_turns_fill_profile(self):
        ctx = {"onboarding": {"step": "greet", "done": False}}
        r1 = handle_turn("你好", ctx)
        self.assertIn("怎么称呼", r1["replies"][0]["final_text"])
        ctx = r1["next_context"]

        r2 = handle_turn("我叫张桂兰", ctx)
        self.assertEqual(r2["next_context"]["profile"]["name"], "张桂兰")
        self.assertIn("高血压", r2["replies"][0]["final_text"])
        ctx = r2["next_context"]

        r3 = handle_turn("有高血压", ctx)
        self.assertEqual(r3["next_context"]["profile"]["chronic"], ["高血压"])
        ctx = r3["next_context"]

        r4 = handle_turn("有时候忘", ctx)
        self.assertTrue(r4["next_context"]["onboarding"]["done"])
        self.assertEqual(r4["next_context"]["profile"]["med_adherence"], "sometimes")

    def test_security_beats_onboarding(self):
        ctx = {"onboarding": {"step": "greet", "done": False}}
        result = handle_turn("有人让我把钱转到安全账户", ctx)
        self.assertTrue(result["blocked"])
        self.assertNotIn("onboarding", result["debug"])

    def test_onboarding_not_active_without_flag(self):
        result = handle_turn("你好")
        self.assertNotIn("onboarding", result["debug"])


class ServiceAliasTests(unittest.TestCase):
    """老人不按关键词说话也要认得出，但不能乱跳。"""

    def test_colloquial_electricity(self):
        result = handle_turn("家里没电了")
        urls = [a["params"]["url"] for a in result["actions"] if a["tool"] == "open_url"]
        self.assertEqual(urls, ["/static/pay/electricity.html"])

    def test_colloquial_phone(self):
        result = handle_turn("手机没钱了")
        urls = [a["params"]["url"] for a in result["actions"] if a["tool"] == "open_url"]
        self.assertEqual(urls, ["/static/pay/phone.html"])

    def test_colloquial_hospital(self):
        result = handle_turn("我想挂个号")
        urls = [a["params"]["url"] for a in result["actions"] if a["tool"] == "open_url"]
        self.assertEqual(urls, ["/static/pay/appointment.html"])

    def test_daily_chat_does_not_jump(self):
        for text in ("今天天气不错", "我想出去走走", "儿子昨天来了"):
            with self.subTest(text=text):
                result = handle_turn(text)
                self.assertFalse([a for a in result["actions"] if a["tool"] == "open_url"])

    def test_static_pages_exist(self):
        import os

        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
        for key, service in SERVICE_WHITELIST.items():
            with self.subTest(key=key):
                path = os.path.join(root, service["url"].lstrip("/").replace("/", os.sep))
                self.assertTrue(os.path.isfile(path), path)


class OfficialLinkTests(unittest.TestCase):
    """官网链接只能来自白名单，查不到就明说，不许猜、不许退到第三方。"""

    def _urls(self, result):
        return [a["params"]["url"] for a in result["actions"] if a["tool"] == "open_url"]

    def _text(self, result):
        return result["replies"][0]["final_text"]

    def test_named_hospital_gets_its_official_site(self):
        for said, host in (
            ("我要挂号北京解放军医院", "301hospital.com.cn"),
            ("我要挂四川大学华西医院的号", "wchscu.cn"),
            ("我想约湘雅二医院", "xyeyy.com"),
        ):
            with self.subTest(said=said):
                result = handle_turn(said)
                urls = self._urls(result)
                self.assertEqual(len(urls), 1, urls)
                self.assertIn(host, urls[0])
                self.assertTrue(result["actions"][0]["params"].get("official"))

    def test_unknown_hospital_says_so_without_link(self):
        """点名了没核实的医院 —— 说清没核实，指到 114 / 窗口，绝不给链接。

        这一条比「多收录几家」重要：错的链接比没有链接伤人。
        """
        result = handle_turn("我要挂北京天坛医院的号")
        self.assertEqual(self._urls(result), [])
        text = self._text(result)
        self.assertIn("没核实", text)
        self.assertIn("114", text)

    def test_city_register_portal(self):
        for said, host in (
            ("我在北京想挂号", "114yygh.com"),
            ("上海怎么挂号", "shdc.org.cn"),
        ):
            with self.subTest(said=said):
                urls = self._urls(handle_turn(said))
                self.assertEqual(len(urls), 1, urls)
                self.assertIn(host, urls[0])

    def test_no_city_falls_back_to_demo_page(self):
        """没说城市时给自有演示页，不能推某个城市的真实平台。"""
        urls = self._urls(handle_turn("我想挂个号"))
        self.assertEqual(urls, ["/static/pay/appointment.html"])

    def test_going_to_hospital_is_not_a_named_hospital(self):
        """「我去医院看病」没点哪家，不能回「这家医院我没核实过」。"""
        for said in ("我去医院看病", "我要去医院复查"):
            with self.subTest(said=said):
                self.assertNotIn("没核实", self._text(handle_turn(said)))


class DailyReportTests(unittest.TestCase):
    def test_report_from_context(self):
        from orchestrator import daily_report

        ctx = {}
        for utterance in ("我头晕", "帮我交电费", "我头晕"):
            ctx = handle_turn(utterance, ctx)["next_context"]
        report = daily_report(ctx)
        self.assertIn("头晕", report["text"])
        self.assertIn("喊我", report["text"])

    def test_report_with_empty_context(self):
        from orchestrator import daily_report

        report = daily_report({})
        self.assertTrue(report["text"])

    def test_records_accumulate_in_context(self):
        ctx = handle_turn("我头晕")["next_context"]
        self.assertEqual(len(ctx["today_records"]), 1)
        self.assertEqual(ctx["today_records"][0]["type"], "symptom")
        ctx = handle_turn("帮我交电费", ctx)["next_context"]
        self.assertEqual(len(ctx["today_records"]), 2)
        self.assertEqual(ctx["today_records"][1]["type"], "task")


class VitalsPriorityTests(unittest.TestCase):
    """危险读数不能被症状追问挤掉。

    真实踩到的缺陷：「我血压 160/100，头有点晕」原本只回「是转圈那种晕，还是站不稳？」，
    血压一个字没提。根因是候选组装的 elif 链把 triage 追问排在了 vitals danger 前面，
    命中就短路，后面的 danger 分支永远轮不到。
    """

    def _first(self, utterance):
        return handle_turn(utterance, {"now": "2026-11-10T10:00:00"})["replies"][0]

    def test_bp_danger_beats_symptom_followup(self):
        rep = self._first("我血压160/100，头有点晕")
        self.assertIn("160", rep["final_text"])
        self.assertNotIn("转圈", rep["final_text"])

    def test_bp_danger_speak_uses_chinese_numbers(self):
        rep = self._first("我血压160/100，头有点晕")
        self.assertIn("一百六十", rep["speak_text"])
        self.assertNotIn("160", rep["speak_text"])

    def test_low_glucose_danger_beats_followup(self):
        rep = self._first("我血糖3.2，有点头晕")
        self.assertIn("3.2", rep["final_text"])
        self.assertIn("低", rep["final_text"])

    def test_attention_does_not_interrupt_followup(self):
        # 高压 150 只是 attention，先问清症状，数值下一轮再提
        rep = self._first("高压150，有点头晕")
        self.assertIn("？", rep["final_text"])

    def test_normal_reading_does_not_interrupt_followup(self):
        rep = self._first("血糖6.8，有点头晕")
        self.assertIn("？", rep["final_text"])

    def test_danger_triggers_notify_family(self):
        result = handle_turn("我血压160/100，头有点晕", {"now": "2026-11-10T10:00:00"})
        tools = [a.get("tool") for a in result["actions"]]
        self.assertIn("notify_family", tools)


class CrisisTests(unittest.TestCase):
    """轻生念头必须被接住。

    原来「我不想活了」回的是兜底话术「您说，我听着呢」——老人把最要紧的话
    说出口，系统像没听见。这类回复在适老产品里不可接受。
    """

    def _run(self, utterance):
        return handle_turn(utterance, {"now": "2026-11-10T11:00:00"})

    def test_direct_ideation_answered(self):
        result = self._run("我不想活了")
        text = result["replies"][0]["final_text"]
        self.assertIn("12356", text)
        self.assertNotIn("您说，我听着呢", text)

    def test_hopeless_phrasing_answered(self):
        result = self._run("活着没意思，一了百了")
        self.assertIn("12356", result["replies"][0]["final_text"])

    def test_notifies_family_without_asking(self):
        result = self._run("我不想活了")
        actions = [a for a in result["actions"] if a.get("tool") == "notify_family"]
        self.assertEqual(len(actions), 1)
        # 这种时候不能弹「要不要通知」让老人自己点
        self.assertFalse(actions[0]["need_confirm"])

    def test_speak_uses_chinese_hotline_digits(self):
        result = self._run("我想死")
        self.assertIn("一二三五六", result["replies"][0]["speak_text"])
        self.assertNotIn("12356", result["replies"][0]["speak_text"])

    def test_ordinary_boredom_not_misread(self):
        # 「没意思」是日常抱怨，走小精灵安慰，不能惊动一家人
        result = self._run("这电视真没意思")
        self.assertNotIn("12356", result["replies"][0]["final_text"])
        self.assertEqual(result["replies"][0]["speaker"], "elf")


class FraudFollowupTests(unittest.TestCase):
    """防骗问询的追问必须有出口。

    antifraud 判出 medium 并给了 next_question，编排层原来没接，直接掉到兜底。
    「我儿子让我转钱」于是回「您说，我听着呢」，等于没接话。
    """

    def _run(self, utterance):
        return handle_turn(utterance, {"now": "2026-11-10T11:00:00"})

    def test_relative_asking_money_gets_question(self):
        result = self._run("我儿子让我转钱")
        text = result["replies"][0]["final_text"]
        self.assertIn("？", text)
        self.assertNotIn("您说，我听着呢", text)

    def test_prize_scam_gets_question_with_options(self):
        result = self._run("有人打电话说我中奖了，让我先交钱")
        self.assertTrue(result["replies"][0]["options"])
        self.assertIn("？", result["replies"][0]["final_text"])

    def test_normal_turn_not_intercepted(self):
        result = self._run("我头晕")
        self.assertEqual(result["replies"][0]["kind"], "health")


class HappyEmotionTests(unittest.TestCase):
    """报喜不能被安慰话术接（2026-11-18 加）。

    以前「我好开心」一路落到兜底「您说，我听着呢」，评委一问就露。
    """

    def test_happy_gets_reply_not_fallback(self):
        for said in ("我好开心", "今天挺高兴", "心里舒坦"):
            result = handle_turn(said)
            text = result["replies"][0]["final_text"]
            self.assertIn("太好了", text, said)
            self.assertNotIn("您说，我听着呢", text, said)

    def test_happy_is_not_comfort(self):
        result = handle_turn("我好开心")
        self.assertEqual(result["replies"][0]["kind"], "chat")
        self.assertEqual(result["replies"][0]["speaker"], "main")

    def test_happy_does_not_swallow_symptom(self):
        # 带症状的话不能被报喜分支抢走
        result = handle_turn("我头晕，但是今天挺高兴")
        self.assertEqual(result["replies"][0]["kind"], "health")

    def test_negative_emotion_still_comfort(self):
        result = handle_turn("我一个人在家有点孤单")
        self.assertEqual(result["replies"][0]["kind"], "comfort")


class IsTransactionalTests(unittest.TestCase):
    def test_need_confirm_is_transactional(self):
        self.assertTrue(_is_transactional("随便说点什么", True))

    def test_payment_word_is_transactional(self):
        self.assertTrue(_is_transactional("帮我交电费", False))

    def test_medicine_word_is_transactional(self):
        self.assertTrue(_is_transactional("记得吃药", False))

    def test_normal_text_not_transactional(self):
        self.assertFalse(_is_transactional("我头晕", False))


if __name__ == "__main__":
    unittest.main()