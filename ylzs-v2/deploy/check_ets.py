# 鸿蒙端小窗自动开窗的静态校验（2026-12-05）
#
# 为什么只能静态查：这台机器上没有 hvigorw（鸿蒙的构建器随 DevEco 安装），
# 编译要在用户的 DevEco Studio 里做。所以这里守的是**接线**：
# 后端给了信号、端侧有没有人接、接到了有没有真的去开窗。
#
# 它守的不是「写得好看」，是三件会让功能整体静默失效的事：
#   ① 后端给 pip 字段，端侧 ReplyItem 里没这个字段 → 解析完就丢，永远不触发；
#   ② hooks.pip 接了但没有一行去调 openPip → 信号收到了没人动作；
#   ③ 自动开窗时顺手念 INTRO_PIP → 后端已经说过一遍，再说一遍成两句客套话。
#
# 跑法：python deploy/check_ets.py
import io
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# YLZS_ETS 可以指向一份临时副本 —— 用来做反证（改坏一处，看断言会不会红）。
# 不做反证的断言等于没写：它可能永远绿。
ETS = os.environ.get("YLZS_ETS") or os.path.join(
    ROOT, "..", "ylzs-harmony", "entry", "src", "main", "ets")
if not os.path.isdir(ETS):
    ETS = "D:/ylzs-harmony/entry/src/main/ets"

fails = []
n = 0


def rd(p):
    with io.open(p, encoding="utf-8") as f:
        return f.read()


def code_only(src):
    """剥掉注释再查。

    为什么非剥不可（反证当场抓到）：把 `this.hooks.pip(turn.pip);` 前面加
    `//` 注释掉，字符串里照样有这一串，断言照样绿 —— 那就是一条假断言。
    同族的坑本项目已经踩过：注释说「另一条路会接」，代码里没有，两个都错
    谁也发现不了。凡是查「有没有这行代码」的断言，都必须先剥注释。
    不写完整词法器，够用就行：这个仓库里没有块注释套块注释。
    """
    out, in_block = [], False
    for ln in src.split("\n"):
        t = ln
        if in_block:
            j = t.find("*/")
            if j < 0:
                continue
            t = t[j + 2:]
            in_block = False
        i = t.find("/*")
        if i >= 0 and t.find("*/", i) < 0:
            in_block = True
            t = t[:i]
        k = t.find("//")
        if k >= 0:
            t = t[:k]
        out.append(t)
    return "\n".join(out)


def ok(cond, msg, why=""):
    global n
    n += 1
    if not cond:
        fails.append(msg + ("（" + why + "）" if why else ""))
        print("  FAIL " + msg)
    else:
        print("  OK   " + msg)


def main():
    api_p = os.path.join(ETS, "net", "Api.ets")
    call_p = os.path.join(ETS, "voice", "Call.ets")
    idx_p = os.path.join(ETS, "pages", "Index.ets")
    for p in (api_p, call_p, idx_p):
        if not os.path.isfile(p):
            print("找不到源文件：" + p)
            return 2

    API = code_only(rd(api_p))
    CALL = code_only(rd(call_p))
    IDX = code_only(rd(idx_p))

    print("=== ① 接口层：pip 字段进得来 ===")
    ok("pip?: string" in API,
       "ReplyItem 里有 pip 字段", "后端给了字段、这里没有，解析完就丢")
    ok("t.pip = list[0].pip" in API,
       "Turn 真的把 pip 取出来了", "只声明不赋值，读到的永远是空串")
    ok("pip: string = ''" in API,
       "Turn 上有 pip 的默认值（空串＝跟小窗无关）")

    print("=== ② 通话层：信号递得出去 ===")
    ok("pip: (sig: string) => void" in CALL,
       "CallHooks 新增了 pip 回调", "后端说了、Call 不往外递，页面永远收不到")
    ok("this.hooks.pip(turn.pip)" in CALL,
       "sayTurn 里真的调了它", "声明了回调没人调，等于没有")
    # 顺序：先 reply 后 pip。先开窗后出字的话，老人先看见一个不认识的小方块。
    i_rep = CALL.find("this.hooks.reply(show, speak")
    i_pip = CALL.find("this.hooks.pip(turn.pip)")
    ok(0 < i_rep < i_pip,
       "先出字、后开窗（顺序对）", "先开窗后出字，他先看见一个不认识的小方块")

    print("=== ③ 页面层：收到信号真去开窗 ===")
    ok("this.call.hooks.pip = " in IDX,
       "页面接了 hooks.pip", "Call 递出来没人接，这条链断在最后一米")
    ok("sig === 'yes'" in IDX and "this.openPip(true)" in IDX,
       "只对 yes 动作，且传 auto=true",
       "对 ask 也开就成了「问了就当答应」")
    ok("auto: boolean = false" in IDX or "auto: boolean = false" in IDX.replace(" ", ""),
       "openPip 有 auto 形参（手动那条路不受影响）")

    print("=== ④ 手动入口还在（加了自动不能把旧路挤掉）===")
    ok("Button('小窗')" in IDX,
       "三颗键里的「小窗」还在")
    ok("this.openPip();" in IDX,
       "那颗键仍连着 openPip（默认 auto=false）")

    print("=== ⑤ 自动开窗时不许重复念开场 ===")
    # 要求：INTRO_PIP 那次 aside 必须在 `if (!auto)` 里面。
    i_auto = IDX.find("if (!auto)")
    i_intro = IDX.find("this.call.aside(INTRO_PIP)")
    ok(i_auto > 0 and i_intro > i_auto,
       "INTRO_PIP 只在 !auto 时念",
       "后端已经说过「这就开，您点一步我念一句」，再念一遍是两句客套话")
    # 反证：把 if (!auto) 去掉以后，上面那条必须红 —— 这里用「auto 只出现两次」间接守
    ok(IDX.count("auto") >= 3,
       "auto 这个开关真被用到（不是写了个形参不用）")

    print("=== ⑥ 端侧不许自己判答应词（判据只有后端一处）===")
    bad = []
    for w in ('=== \'要\'', '=== "要"', "=== '好的'", '=== "好的"'):
        if w in IDX or w in CALL or w in API:
            bad.append(w)
    ok(not bad,
       "端侧没有答应词表", "端侧再判一遍＝第二套真源：" + "、".join(bad))
    ok("pip === 'yes'" in IDX or "sig === 'yes'" in IDX,
       "只认后端给的 yes（不认字面「要」）")

    print("=== ⑥b 开窗前先探能力（2026-12-14 借不到真机、要拿模拟器演时补的）===")
    # 为什么这条值得单立一段：模拟器上没有「智慧多窗」那一页设置，
    # isPiPEnabled() 照样返 false。只探开关的话，start() 会回一句
    # 「您把画中画关了」——人去设置里翻半天找不到，实际是这台机器没长能力。
    # 判据落在**顺序**上：能力探测必须排在开关探测前面。
    pip_p = os.path.join(ETS, "pip", "PipManager.ets")
    PIP = code_only(rd(pip_p)) if os.path.isfile(pip_p) else ""
    ok(len(PIP) > 0, "PipManager.ets 在", "小窗本体不在，整个 PiP 路无从谈起")
    i_cap = PIP.find("canIUse('SystemCapability.Window.SessionManager')")
    i_sw = PIP.find("PiPWindow.isPiPEnabled()")
    ok(i_cap > 0, "开窗前探了窗口会话能力",
       "不探能力只探开关，模拟器上会报成「您把画中画关了」")
    ok(0 < i_cap < i_sw, "能力探测排在开关探测之前",
       "顺序反了，先撞上那句误导话，探测白写")
    ok("没有画中画能力" in PIP, "缺能力时说的是「这台设备没有」，不是「您关了」")

    # ── 以下四段是 2026-12-07 新增：同意门禁 / 字号三档 / 桌面卡片 / 资源 ──
    MAIN = os.environ.get("YLZS_MAIN") or os.path.dirname(ETS)
    consent_p = os.path.join(ETS, "data", "Consent.ets")
    type_p = os.path.join(ETS, "data", "Typeface.ets")
    formab_p = os.path.join(ETS, "form", "EntryFormAbility.ets")
    card_p = os.path.join(ETS, "form", "pages", "Card.ets")
    module_p = os.path.join(MAIN, "module.json5")
    cfg_p = os.path.join(MAIN, "resources", "base", "profile", "form_config.json")
    str_p = os.path.join(MAIN, "resources", "base", "element", "string.json")

    CONSENT = code_only(rd(consent_p)) if os.path.isfile(consent_p) else ""
    TYPE = code_only(rd(type_p)) if os.path.isfile(type_p) else ""
    FORMAB = code_only(rd(formab_p)) if os.path.isfile(formab_p) else ""
    CARD = code_only(rd(card_p)) if os.path.isfile(card_p) else ""
    # 这三个是 json/json5，不能剥注释：URL 里的 // 会被当成行注释切掉
    MOD = rd(module_p) if os.path.isfile(module_p) else ""
    CFG = rd(cfg_p) if os.path.isfile(cfg_p) else ""
    STR = rd(str_p) if os.path.isfile(str_p) else ""

    print("=== ⑧ 首启同意：门禁真的挡在开麦前面 ===")
    ok(len(CONSENT) > 0, "Consent.ets 存在")
    ok("return false" in CONSENT, "读不到就当没同意过")
    ok(CONSENT.count("return true") == 0,
       "Consent 里没有任何一条 return true",
       "有一条就说明「不知道」被当成「同意过」，比不弹还糟")
    ok("Consent.setAgreed()" in IDX, "页面把同意写进磁盘了")
    ok("this.agreedMemo" in IDX, "内存里也记一份（磁盘写失败时点了同意还能用）")
    i_gate = IDX.find("if (!this.agreedMemo)")
    i_mic = IDX.find("this.askMic(ctx)")
    ok(0 < i_gate < i_mic, "开麦之前先过同意闸",
       "闸排在 askMic 之后＝没同意也能开麦")
    i_home = IDX.find("this.HomeView()")
    i_legal = IDX.find("this.LegalView()")
    ok(0 < i_home < i_legal, "说明层叠在主屏之上（Stack 后写的在上）")
    ok("History.clear()" in IDX, "「忘掉」真调了清空",
       "只写「能删」却没有清空＝空许诺")
    ok("Consent.setRefused()" in IDX, "拒绝过要记下来",
       "不记的话下次打开又一屏文字堵他，他以为 App 坏了")

    print("=== ⑨ 字号：三档，且没有一处写死 ===")
    ok(len(TYPE) > 0, "Typeface.ets 存在")
    ok("[1.0,1.15,1.3]" in TYPE.replace(" ", ""),
       "三档倍率在文件里", "改档不生效，先看这张表")
    ok("Typeface.setLevel(i)" in IDX, "点档位真落盘")
    ok("Typeface.rate(this.fsLevel)" in IDX, "字号走的是倍率")
    import re as _re
    naked = _re.findall(r"\.fontSize\((\d+)\)", IDX)
    ok(len(naked) == 0, "Index 里没有裸 fontSize 数字",
       "漏一处，那一处永远停在标准档：" + "、".join(naked[:5]))

    print("=== ⑩ 桌面卡片：声明、页面、键名三样齐 ===")
    ok('"type": "form"' in MOD, "module.json5 声明了 form 类型")
    ok("ohos.extension.form" in MOD, "metadata 指向 form_config",
       "少了它系统认不到卡片，长按应用没有卡片可选")
    ok("/ets/form/EntryFormAbility.ets" in MOD.replace("./", "/"),
       "卡片能力指向真实路径")
    ok("onAddForm" in FORMAB and "onUpdateForm" in FORMAB,
       "两个钩子都在", "只有 onAddForm 的话卡片永远不换问候")
    ok("formProvider.updateForm" in FORMAB, "按点刷新真调了接口")
    ok('"2*2"' in CFG, "form_config 声明了 2x2")
    ok("greet" in FORMAB and "@LocalStorageProp('greet')" in CARD,
       "greet 键两边写法一致", "差一个字母就永远显示默认值")
    ok("hint" in FORMAB and "@LocalStorageProp('hint')" in CARD,
       "hint 键两边写法一致")
    ok("postCardAction" in CARD, "点卡片真能进 App", "没有它卡片只是一张图")
    ok("abilityName: 'EntryAbility'" in CARD, "跳的是主 Ability")

    print("=== ⑪ 资源引用都有落 ===")
    for key in ("form_label", "form_ability_desc", "form_display_name", "form_desc"):
        ok(('"name": "' + key + '"') in STR, "string.json 有 " + key,
           "引用不存在的 string，编译告警或显示成空")

    print("=== ⑫ 语音引擎超时与语速参数（2026-12-08）===")
    voice_p = os.path.join(ETS, "voice", "Voice.ets")
    VOICE = code_only(rd(voice_p)) if os.path.isfile(voice_p) else ""
    ok("ENGINE_TIMEOUT_MS" in VOICE, "语音引擎有超时常量")
    ok("ENGINE_TIMEOUT_MS: number = 4000" in VOICE, "超时定在 4 秒")
    ok("Promise.race" in VOICE, "createEngine 被 race 兜住",
       "少了它，引擎卡住时通话页永远停在「正在准备」")
    ok(0 <= VOICE.find("Promise.race") < VOICE.find("this.engine = eng"),
       "先 race 再赋值（顺序反了等于没兜）")
    # 官方 extraParams 只认 speed（0.5~2，默认 1）。华为实践中心那篇案例写的是 'rate'，
    # 编译能过、运行静默失效 —— 所以这里钉死 speed，防止以后照着案例改回去。
    ok("'speed': 0.9" in VOICE, "语速 key 是 speed",
       "写成 rate 属于静默失效：编译过、声音一点不变")
    ok("'rate'" not in VOICE, "没有混进 rate 这个不存在的 key")

    print("=== ⑬ 播报结束回调（onComplete，2026-12-08）===")
    # type=0 是「合成完」（音频还在放），1 才是「播完」。认错 0 会早开麦。
    ok("private markDone(" in VOICE, "有结束回调的处理函数")
    ok("type !== 1" in VOICE, "只认 type=1（播完），不认 type=0（合成完）",
       "认了 0 就会在还没念完时开麦，把小智自己的声音录回去")
    ok("requestId !== this.cur" in VOICE, "回调要核对 requestId",
       "不核对的话上一句的迟到回调会把这一句放掉")
    ok("Date.now() < this.trustAfter" in VOICE, "有「早到回调不信」的下界",
       "回调不可信时宁可等估时上限，也不能早开麦")
    ok("this.attach();" in VOICE, "引擎建好立刻挂回调")
    ok("setTimeout(end, upper)" in VOICE, "估时计时器仍在当兜底",
       "删了它，回调挂不上时这句就永远不 resolve，通话卡死")
    ok("this.cur = '';" in VOICE, "stop 时作废当前句")

    print("=== ⑭ SDK 声明版本（双音色取舍的钉子，2026-12-08）===")
    # 材料 3.8「声音」那段写的是：男声 `person: 21` 要 `downloadVoice` 下载，
    # 而该接口 @since 5.1.1(19)，本项目声明 5.0.0(12) 所以调不到。
    # 这三个数字一变，那段结论就作废 —— 与其靠人记，不如钉在这里。
    ROOT = os.path.dirname(os.path.dirname(os.path.dirname(MAIN)))
    BP = os.path.join(ROOT, "build-profile.json5")
    if os.path.isfile(BP):
        bpt = open(BP, encoding="utf-8").read()
        # 只取这一行里的值，不做全文子串判断 —— 全文里 "(19)" 这种字样在别处也可能出现
        ver = ""
        if '"compatibleSdkVersion": "' in bpt:
            ver = bpt.split('"compatibleSdkVersion": "')[1].split('"')[0]
        ok(ver == "5.0.0(12)",
           "声明的最低版本仍是 5.0.0(12)",
           "材料按这个写的；改了必须重写 3.8「声音」那段")
        api = 0
        if ver.endswith(")") and "(" in ver:
            try:
                api = int(ver[ver.rindex("(") + 1:-1])
            except ValueError:
                api = 0
        ok(0 < api < 19,
           "声明的 API 级别低于 19（男声音色包的门槛）",
           "当前 %s：抬到 19 以上就能装 person 21，材料不能再说「做不出来」" % (ver or "空"))
    else:
        # 静默跳过等于「没跑到当没问题」。至少让人看见这节没执行。
        print("  SKIP  找不到 %s，⑭ 两条未执行" % BP)

    print("=== ⑦ 基本完整性（引号、括号）===")
    for name, src in (("Api.ets", API), ("Call.ets", CALL), ("Index.ets", IDX),
                      ("Consent.ets", CONSENT), ("Typeface.ets", TYPE),
                      ("EntryFormAbility.ets", FORMAB), ("Card.ets", CARD)):
        # 去掉注释再数，注释里的中文引号不参与
        lines = []
        for ln in src.split("\n"):
            t = ln.strip()
            if t.startswith("//") or t.startswith("*") or t.startswith("/*"):
                continue
            lines.append(ln)
        body = "\n".join(lines)
        ok(body.count("{") == body.count("}"),
           name + " 花括号配对", "%d 开 / %d 闭" % (body.count("{"), body.count("}")))
        ok(body.count("(") == body.count(")"),
           name + " 圆括号配对", "%d 开 / %d 闭" % (body.count("("), body.count(")")))

    print("")
    print("合计 %d 项，失败 %d 项" % (n, len(fails)))
    return 0 if not fails else 1
if __name__ == "__main__":
    sys.exit(main())
