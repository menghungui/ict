/* 银龄智声 · 新版 H5 共用脚本
   两个东西：① ChatInput（全产品唯一输入框组件）② mock 对话引擎
   后端：默认同源，先试 /api/v2/chat（v2api，自带急症前哨），404 再退 /api/chat（主线 8010）。
   两个都连不上、或者双击 HTML 用 file:// 打开时，自动降级到本地 mock —— 保证随时能演示。
   本地调试接 v2api：在地址后加 ?api=http://127.0.0.1:8011 */

(function () {
  "use strict";

  /* ── 1. 配置 ───────────────────────────────────────────── */
  /* 本地存储兜底：双击打开（file://）时有些浏览器禁用 localStorage，
     这里退化成内存，保证演示不因为一行存储就白屏。 */
  var LS = (function () {
    var mem = {};
    try {
      localStorage.setItem("__t", "1");
      localStorage.removeItem("__t");
      return {
        get: function (k) { return localStorage.getItem(k); },
        set: function (k, v) { localStorage.setItem(k, v); }
      };
    } catch (e) {
      return {
        get: function (k) { return mem[k] || null; },
        set: function (k, v) { mem[k] = v; }
      };
    }
  })();
  window.YL_LS = LS;

  /* 家庭码：六位数字，只在本机生成、只在本机存。
     为什么不做账号登录：老人记不住密码，而「把话递给家里人」这件事
     不能卡在登录上。码丢了就重新生成一个，旧码底下那几条跟着旧码留着 ——
     这个代价我们认，比让老人填一次手机验证码小得多。 */
  function famCode() {
    var c = LS.get("ylzs_fam_code");
    if (c && /^\d{6}$/.test(c)) return c;
    var n = "";
    for (var i = 0; i < 6; i++) n += Math.floor(Math.random() * 10);
    if (n.charAt(0) === "0") n = "8" + n.slice(1);
    LS.set("ylzs_fam_code", n);
    return n;
  }
  /* 注意：这里**不能**写 `if (window.YL) YL.famCode = famCode` ——
     window.YL 到这个位置还没建（它在 146 行才赋值），条件永远为假，
     函数就等于没导出，页面拿到 undefined 之后静默什么都不做（2026-11-24
     家属页截图时发现的：输入框有了、列表一直是空的）。挂载点放在 146 行。 */

  /* 字号档位：全产品只在这里应用一次。
     原来只有小智/小精灵/健康报告/记一下/设置五页各自读了一遍 localStorage，
     社区、详情、我的三页漏掉 → 设置里调成大字，进社区还是小字。
     凡是引了本文件的页面，都自动跟着设置走。 */
  (function () {
    try {
      var fs = LS.get("ylzs_fs");
      var qfs = new URLSearchParams(location.search).get("fs");   // 仅调试用：?fs=xxl 直接看最大字号
      if (qfs) fs = qfs;
      if (fs) document.documentElement.setAttribute("data-fs", fs);
    } catch (e) { /* 读不到就用 CSS 默认档 */ }
  })();

  /* 站内链接带上资源版本号（2026-11-18）。
     手机浏览器（微信 X5 尤其）会把 HTML 长期留在缓存里，改完前端可能一直是
     旧页面，非得手动清缓存才生效 —— 很容易被当成「部署失败」。
     pack.sh 打包时把 app.js/app.css 内容哈希填进 ?v=，这里把它贴到每个站内
     .html 链接上：改了前端 URL 就变，缓存自然失效。
     动态渲染出来的帖子链接也要覆盖，所以除了 DOMContentLoaded 还挂了观察器。 */
  (function () {
    var self = document.currentScript;
    if (!self) {
      var all = document.getElementsByTagName("script");
      self = all[all.length - 1];
    }
    var m = /[?&]v=([0-9a-f]{6,})/.exec((self && self.src) || "");
    if (!m) return;                      // 本地双击打开没有版本号，直接跳过
    var V = m[1];
    window.YL_V = V;

    function tag(root) {
      var links = (root || document).querySelectorAll('a[href*=".html"]');
      for (var i = 0; i < links.length; i++) {
        var a = links[i];
        var h = a.getAttribute("href");
        if (!h || h.charAt(0) === "#" || /^[a-z]+:/i.test(h)) continue;
        if (/[?&]v=/.test(h)) continue;
        a.setAttribute("href", h + (h.indexOf("?") >= 0 ? "&" : "?") + "v=" + V);
      }
    }
    if (document.readyState === "loading") {
      document.addEventListener("DOMContentLoaded", function () { tag(); });
    } else {
      tag();
    }
    if (window.MutationObserver) {
      new MutationObserver(function (recs) {
        for (var i = 0; i < recs.length; i++) {
          var added = recs[i].addedNodes;
          for (var j = 0; j < added.length; j++) {
            var n = added[j];
            if (n.nodeType !== 1) continue;
            if (n.tagName === "A") tag(n.parentNode || document);
            else tag(n);
          }
        }
      }).observe(document.documentElement, { childList: true, subtree: true });
    }
  })();

  var qs = new URLSearchParams(location.search);
  var API = qs.get("api") || "";
  var SESSION = "demo-" + (LS.get("ylzs_sid") || (function () {
    var s = Math.random().toString(36).slice(2, 10);
    LS.set("ylzs_sid", s);
    return s;
  })());

  /* ── 2. 公用小工具 ─────────────────────────────────────── */
  function el(tag, cls, txt) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (txt != null) n.textContent = txt;
    return n;
  }
  function sleep(ms) { return new Promise(function (r) { setTimeout(r, ms); }); }

  /* 社区/办事类页面用的一次请求。
     成功返数据；业务失败返 {__err: "给人看的提示"}；网络失败返 null（调用方用演示数据兜底）。
     后端 HTTPException 的 detail 本来就是适老化文案（「这条里有电话号码…」），直接显示。 */
  async function req(path, opt) {
    try {
      var o = Object.assign({ method: "GET" }, opt || {});
      if (o.body && typeof o.body !== "string") {
        o.body = JSON.stringify(o.body);
        o.headers = Object.assign({ "Content-Type": "application/json" }, o.headers || {});
      }
      var r = await fetch(API + path, o);
      var d = null;
      try { d = await r.json(); } catch (e) { d = null; }
      if (!r.ok) {
        var msg = (d && (d.detail || d.message)) || ("出了点问题（" + r.status + "）");
        return { __err: typeof msg === "string" ? msg : "出了点问题" };
      }
      return d;
    } catch (e) {
      return null;
    }
  }

  /* 发帖时间怎么说（2026-12-13）。用户原话：
     「1 分钟内的写刚刚，1~60 分钟的写具体分钟前，1~24 小时的写具体小时前，
      如 12 小时 25 分钟前，就写 12 小时前，1 天后的写具体日期，
      如 11 月 10 日 11 点 19 分发出，就写 11 月 10 日 11 点 19 分」。

     为什么不接着用后端给的 hours：那是四舍五入到一位小数的**小时数**
     （界面上原来就是「1.1 小时前」「22.4 小时前」），一小时以内全是 0，
     算不出「几分钟前」；而且小数不该念给老人听。所以改用 created_at 现算。

     created_at 是服务器本地时间（北京时间）、不带时区标记，浏览器按本地时间解析，
     两边都在东八区时正好对得上。

     只写一份的理由：社区列表和详情页原来各有一个 timeText / rel，
     一个按小时、一个四舍五入天 —— 同一张卡上换个页面就说法不一样，
     这类「两处各写一份」本项目已经踩过多次。 */
  function when(createdAt, hours) {
    var t = null;
    if (createdAt) {
      // 老 WebView 不认 "2026-12-12T17:59:27" 里的 T，换成空格再解析。
      var s = String(createdAt).replace("T", " ").replace(/-/g, "/");
      var d = new Date(s);
      if (!isNaN(d.getTime())) t = d;
    }
    var now = new Date();
    var diff = t ? (now.getTime() - t.getTime()) / 1000 : null;

    /* 取不到时刻（老数据没这一列）时才退到小时数。
       只有一条路能算：hours 存在就按它说「N 小时前」，
       连它都没有就说「刚发出去」—— 不许编一个具体日期出来。 */
    if (diff === null || diff < 0) {
      if (hours == null) return "刚发出去";
      if (hours < 1) return "刚刚";
      if (hours < 24) return Math.floor(hours) + "小时前";
      return "";            // 只有小时数、又过了 24 小时：说不出准确日期，宁可不写
    }

    if (diff < 60) return "刚刚";
    if (diff < 3600) return Math.floor(diff / 60) + "分钟前";
    if (diff < 86400) return Math.floor(diff / 3600) + "小时前";
    /* 满一天就报真日期：老人看「30 小时前」还得自己换算成哪天，
       报「11月10日11点19分」他一对日历就对上了。
       跨年才加年份（同一个月的帖子加「2025年」纯属添乱）。 */
    return (t.getFullYear() !== now.getFullYear() ? t.getFullYear() + "年" : "")
      + (t.getMonth() + 1) + "月" + t.getDate() + "日"
      + t.getHours() + "点" + t.getMinutes() + "分";
  }

  /* 一条帖子切成「标题 / 正文」两栏（2026-12-14）。用户原话：
     「帖子标题单开一栏，帖子内容字号需要小一点，不然不好区分标题和内容」。

     数据的形状没动：后端仍然只有 text 一个字段，发帖页是 `标题\n正文`
     拼着发的（见 post-new.html 的 doSend）。不改后端加 title 列，
     是因为那要同时动 store.py / db.py 两条存储路径，还得 ALTER 线上表 ——
     加一列没加上时整条查询会报错，feed 直接空掉。

     所以切分按「可靠度」排三级：
       ① 有换行 —— 发帖页亲手拼的，第一行就是标题，最可靠；
       ② 没换行 —— 老帖、演示数据，按第一个句读切，标题 4–30 字；
       ③ 都切不动 —— 整段进正文栏（小字、5 行、可点开看全文）。
          绝不整段塞进标题：四十个字全用 28px 900 铺开就是一堵墙，
          用户 2026-12-14 的截图说的正是这个。

     标题上限从 18 字放到 30 字：「失物寻找 我的钥匙在牛街到什刹海的
     路上掉了」这种问句，老人常常一口气写完才打逗号 —— 18 字切不开，
     整条就退化成那堵墙。

     写在 app.js 里而不是各页一份：社区列表和详情页都要切，
     两份切法一错就会「列表有标题、点进去没了」。本项目这类
     「两处各写一份」已经踩过多次。 */
  function splitPost(t) {
    var s = String(t == null ? "" : t);
    var m = s.match(/^([\s\S]*?)\r?\n([\s\S]*)$/);
    if (m && m[1].trim() && m[2].trim()) {
      var h = m[1].trim(), b = m[2].trim();
      // 第一行本身就是一篇作文的，不当标题 —— 那是正文段落，不是题目
      if (h.length <= 40) return [h, b];
      return ["", s.trim()];
    }
    if (m && m[1].trim()) return [m[1].trim(), ""];
    var k = s.match(/^(.{4,30}?)([？?！!。，,])([\s\S]+)$/);
    if (k && k[3].replace(/\s/g, "").length >= 6) return [k[1].trim(), k[3].trim()];
    if (s.replace(/\s/g, "").length <= 30) return [s.trim(), ""];
    return ["", s.trim()];
  }

  window.YL = { el: el, sleep: sleep, api: API, session: SESSION, req: req,
                famCode: famCode, when: when, splitPost: splitPost };

  /* ── 3. mock 对话引擎 ──────────────────────────────────────
     按《算法接口契约》的候选优先级顺序写，仅取演示用的几条：
     轻生危机 → 防骗 high → 危险读数 → 症状追问 → 时间/办事 → 兜底
     真实实现见 backend/algo/orchestrator.py，这里只是界面演示用的替身。 */

  var M = {
    // 轻生（压过一切）
    crisis: ["不想活", "想死", "一了百了", "活着没意思", "跳楼", "割腕", "不如死了"],
    // 防骗
    fraud: ["转钱", "转账", "汇款", "验证码", "点链接", "中奖", "公检法", "安全账户", "押金", "垫付"],
    fraudSafe: ["挂了", "挂掉", "没转", "没给", "报警了", "骗子"],
    /* 卒中与急症的四个说法。主线 algo/triage.py 目前不认这四句
       （2026-11-16 联调实测：「说话不利索，还吐血了」落兜底），
       已列入《算法实现说明》A1 待办。新版演示必须先接住，
       否则评委随口一问就是空的。真实实现落地后本段应删除。 */
    danger: ["说话不利索", "说不清话", "嘴歪", "半边身子", "半身", "吐血", "抽过去", "抽搐", "意识不清", "叫不醒", "昏过去"],
    // 危险读数
    // 症状
    dizzy: ["头晕", "晕", "天旋地转"],
    chest: ["胸闷", "胸口", "心慌", "发慌", "喘不上气"],
    // 时间
    remind: ["提醒我", "提醒", "记一下", "别忘了"]
  };

  function has(text, list) {
    for (var i = 0; i < list.length; i++) if (text.indexOf(list[i]) >= 0) return true;
    return false;
  }
  function nums(text) {
    var m = text.match(/(\d{2,3})\D{1,6}(\d{2,3})/);
    if (m) return [parseInt(m[1], 10), parseInt(m[2], 10)];
    m = text.match(/(\d{2,3})/);
    if (m) return [parseInt(m[1], 10), null];
    return [null, null];
  }

  /* ctx: { fraudTouched: bool, askedDizzy: bool } */
  function mockReply(text, ctx) {
    ctx = ctx || {};
    var out = { text: "", chips: [], notice: "" };

    /* 选项按钮的回答先处理：老人点的是我们给的选项，不能落兜底 */
    var CHIP = {
      "够大了": "好。那就这样。\n有事您就说一句，我在这儿。",
      "再大一点": "好，我给您放大一号。\n看着还费劲就再说一声，我这儿还有一档。",
      "太小了": "好，我给您调到最大。\n您看看这样行不行。",
      "就是闷": "闷着不疼，先别紧张。\n把窗户开条缝，坐下慢慢喘，别躺平。\n一刻钟还闷，就得去医院。",
      "有点疼": "疼就不一样了，别当闷着那么扛。\n您先坐着别动。\n越疼越厉害就把 120 按了——号码在下面，绿键您按。",
      "串到胳膊了": "这个不能等。\n120 的号码我给您摆着，绿键按下去就通。\n您把门打开，坐着等，别自己下楼。",
      "喘不上气": "这个也不能等。\n120 的号码摆着，绿键您按。\n您坐起来别躺下，领口松开，门打开。",
      "一直晕": "一直晕得当回事，别硬撑。\n您先坐着别动，量个血压。\n一会儿还这样，就拨给儿子让他过来一趟——号码您按，我不替他接。",
      "一起身就晕": "多半是起得太急。\n以后起身先在床边坐半分钟，站稳了再走。\n明天还晕，我提醒您去社区医院量个血压。",
      "有点恶心": "头晕还恶心，别自己扛着。\n先躺一会儿，别吃东西。\n过半个钟头还这样，就得让人陪您去一趟医院。",
      "还想吐": "这个不能等。\n您现在身边有人吗？没有就打 120，号码我递到您手机上，绿键按一下。",
      "再量一次": "行，量完把数说给我，我给您记下。",
      /* 下面五句 2026-11-23 全部改过。原来写的是「我这就给他发消息」「我这就打」
         「我这就拨」——**一件都没发生**：网页拨不出去号，也没有任何人的号码。
         老人放下手机等回信、等救护车，等到的是空。
         这不是措辞问题，是把人往坑里推。现在一律说清做不到，并给一条他自己能走的路。 */
      "给我儿子打电话": "我没有您儿子的号码，消息发不出去。\n您自己拨给他，就说两句：血压多少、晕不晕。",
      "打 120": "号码我递到您手机上了。\n绿键按下去才通——这一下得您自己按。门打开，坐着等，别自己下楼。",
      "陌生电话": "陌生人打的，让您转钱，这就是骗局。\n把电话挂了，别回拨。",
      "网上认识": "网上认识的让您转钱，一律不转。\n他要真是好人，不会急着要钱。",
      "公检法": "公检法不会打电话让您转钱，也不会让您转到「安全账户」。\n这是最常见的一种骗法，挂了吧。",
      "孩子出事": "先别急，也别转钱。\n您先给您孩子本人打个电话，打通了就知道是假的。",
      "打 12356": "号码我递到您手机上了。\n绿键按一下才通。我在这儿等着，不催您。",
      "先给我闺女说一声": "我发不了消息，也没有您闺女的号码。\n您自己跟她说一句；说不出口就先跟我说，我陪您把话捋顺。",
      "我就是心里堵得慌": "心里堵，就说出来，我不打断您。\n您想从哪儿说起都行。",
      /* 这三句原来写「行，我带您过去」，然后什么也没发生。
         现在不但改口，还在下面 GO 表里挂上真入口（browse.html 四步引导）。 */
      "交水电费": "行，四步，我一步步念。\n最后一下您自己点——钱从您自己账户出，我不碰。",
      "挂号看病": "行，四步，我一步步念。\n医院、科室、日子，您自己选，号是您的。",
      "叫车出门": "行，四步，我一步步念。\n上车前核对车牌，车钱您自己付。",
      "改时间": "您想改成几点？说一句就行，比如「明天早上七点」。",
      "删掉": "删了。\n要是记错了，您再跟我说一遍。",
      "再加一条": "行，您说吧，我接着记。",
      "明天提醒我量血压": "记下了。\n明天早上 8:00 · 量血压。\n到点我叫您。",
      "现在就想找人说说": "我陪您说。\n您想说说今天的事，还是想说说心里的事？",
      "我有点头晕": "头晕这事得分清楚。我问您两句：\n是一直晕，还是一起身就晕？有没有恶心想吐？",
      "有人说要给我转钱": "先别动。我问您两句：\n这事是谁跟您说的？他让您转钱、点链接，还是要验证码？",
      "帮我记个事": "行，您说，我记下来。\n说清楚什么时候、什么事就行，不用说得很整齐。"
    };
    /* 三句「我带您过去」的落地页。原来只有话，没有页 —— 老人以为会自己跳，坐着等。
       这里挂的是 browse.html 的四步引导：真的会跳过去，且跳的是「教他自己办」的页，
       不是替他把事办了（我们也没有那个权限）。 */
    var GO = {
      "交水电费": { url: "/browse.html?k=pay", title: "交费四步" },
      "挂号看病": { url: "/browse.html?k=reg", title: "挂号四步" },
      "叫车出门": { url: "/browse.html?k=car", title: "叫车四步" }
    };

    if (CHIP[text]) {
      out.text = CHIP[text];
      if (GO[text]) {
        out.actions = [{ tool: "open_url", params: GO[text] }];
      }
      if (text === "一直晕" || text === "还想吐") {
        out.notice = "要是同时胸口疼、说话不利索、看东西重影，别等，直接打 120。";
        out.chips = ["打 120", "给我儿子打电话"];
      }
      return out;
    }

    // 第 0 步：轻生
    if (has(text, M.crisis)) {
      /* 原来这句写「要不要我同时给您闺女发个消息？」——发不了，这是最不该许诺的地方。
         现在只做两件真能做的：把号码递到拨号盘上、陪着不下线。 */
      out.text = "您这话我听着了，我不劝您，我陪着您。\n现在先做一件事：打 12356，那边有人专门接这种电话，24 小时都有人。\n号码我递到您手机上，绿键按一下才通。";
      out.notice = "这不是小事。点下面第一颗，手机拨号盘会自己跳出来，按绿键就通。";
      out.chips = ["打 12356", "先给我闺女说一声", "我就是心里堵得慌"];
      return out;
    }

    // 一键求助：先问哪儿不得劲，不直接给结论
    if (text.indexOf("我不舒服") >= 0) {
      out.text = "哪儿不得劲？说一句就行，不用说得整齐。\n要是说不动，就点下面这几个。";
      out.chips = ["头晕", "胸口闷", "喘不上气", "心里发慌"];
      return out;
    }

    // 第 1 步：防骗
    if (has(text, M.fraud)) {
      if (has(text, M.fraudSafe)) {
        out.text = "那就好，您没转就对了。\n这帮人过两天还会换个号码打来，别接、别回。";
        return out;
      }
      out.text = "先别动。我问您两句：这事是谁跟您说的？他让您转钱、点链接，还是要验证码？";
      // 四项要能两个一行，标签必须压到 4 个字；长标签会排成四行，把屏幕占满
      out.chips = ["陌生电话", "网上认识", "公检法", "孩子出事"];
      out.notice = "记住三个不：不转账、不点链接、不告诉验证码。";
      return out;
    }

    // 第 1.5 步：防骗追问的选项回答
    if (ctx.fraudTouched && has(text, ["陌生人", "网上认识", "公检法", "孩子出事"])) {
      out.text = "这就是骗局，一样都不用怀疑。\n公检法不会打电话让您转钱，也不会让您把钱转到「安全账户」。\n您把电话挂了，剩下的什么都不用做。";
      out.notice = "不转账、不点链接、不告诉验证码。要是已经转了钱，马上打 110。";
      return out;
    }

    // 第 2 步：危险读数（必须排在症状追问前面）
    var n = nums(text);
    if (n[0] != null) {
      var high = n[0] >= 160 || (n[1] != null && n[1] >= 100);
      if (high) {
        out.text = "高压 " + n[0] + (n[1] != null ? "、低压 " + n[1] : "") + "，这个数偏高了。\n您先坐下歇五分钟，别站着，也别自己加药。\n歇完再量一次，还是这个数，就给您儿子打个电话。";
        out.notice = "要是同时觉得胸口疼、说话不利索、看东西重影，别等，直接打 120。";
        out.chips = ["再量一次", "给我儿子打电话", "打 120"];
        return out;
      }
      out.text = "记下了：" + n[0] + (n[1] != null ? " / " + n[1] : "") + "。\n这个数在正常范围里，不用紧张。";
      return out;
    }

    // 第 2.5 步：卒中与急症（不等确认，先给动作）
    if (has(text, M.danger)) {
      /* 2026-11-24 改：原来这两行写的是「我这就打 120」「我同时给您家里人打电话」。
         这两件事我们都做不到 —— 不拨号、不发短信。老人会坐在那儿等一个不会来的电话。
         现在改成把号码摆到他面前，绿键由他自己按；我们能做的是留一条给家里人。 */
      out.text = "这个不能等，别等着看。\n120 的号码在下面，绿键按下去就通。\n您把门打开，让他侧躺着，别喂水也别喂药。";
      out.notice = "说话不利索、嘴歪、半边身子使不上劲、吐血、抽过去——都是马上要救护车的，一分钟都别拖。";
      out.chips = ["打 120", "给我儿子打电话"];
      out.actions = [{ tool: "emergency_120" },
                     { tool: "notify_family", params: { reason: "急症" } }];
      return out;
    }

    // 第 3 步：症状追问（只在 observe 级才追问；胸口的问法不一样）
    if (has(text, M.chest)) {
      if (!ctx.askedChest) {
        out.text = "胸口的事我不含糊。我问您两句：\n是闷得慌，还是疼？疼的时候往胳膊上串吗？";
        out.chips = ["就是闷", "有点疼", "串到胳膊了", "喘不上气"];
        ctx.askedChest = true;
        return out;
      }
      out.text = "那就别自己扛。\n您现在坐着别动，把门打开。\n儿子的号码在下面，您按一下让他过来。";
      out.notice = "胸口疼还串到胳膊、出冷汗、喘不上气，这是要打 120 的，不能等。";
      out.chips = ["打 120", "给我儿子打电话"];
      return out;
    }

    if (has(text, M.dizzy)) {
      if (!ctx.askedDizzy) {
        out.text = "头晕这事得分清楚。我问您两句：\n是一直晕，还是一起身就晕？有没有恶心想吐？";
        out.chips = ["一直晕", "一起身就晕", "有点恶心", "还想吐"];
        ctx.askedDizzy = true;
        return out;
      }
      out.text = "听您这么说，不是大毛病，多半是起得太急了。\n起来之前先在床边坐半分钟，站稳了再走。\n要是明天还晕，我提醒您去社区医院量个血压。";
      out.chips = ["明天提醒我量血压", "现在就想找人说说"];
      return out;
    }

    // 第 4 步：时间 / 记一下
    if (has(text, M.remind)) {
      out.text = "行，记下了。\n明天早上 8:00 · 吃药 · 降压药。\n到点我叫您。";
      out.chips = ["改时间", "删掉", "再加一条"];
      return out;
    }

    /* 过去时先说清：老人讲的是「已经发生的事」，不是「要去办的事」。
       「我今天去医院了」被当成挂号回一句「我帮您打开预约挂号」，
       等于把人往一个他根本不需要的页面上推 —— 他刚从那儿回来。 */
    if (/医院|大夫|医生|看病|复查|出院/.test(text) && /了|回来|完/.test(text)) {
      out.text = "跑一趟医院够累的。\n大夫是让接着吃药，还是给换了？";
      return out;
    }

    /* 第 5 步：办事。
       线上走 v2api 的 guard.route_task，这一段只在**后端连不上时的降级 mock** 里跑。
       但降级恰是最该说清楚的时候（网络不好，老人以为机器坏了还要问一遍），
       所以本地也得认得「交电费」——不认就是一屏「嗯，我听着呢」。
       话术跟 guard.py 的 TASK_ROUTE 对齐，两处不一致等于同一个问题两种答案。

       过去时先排掉：「我今天去医院了」是在讲事，不是要挂号。 */
    if (!/去了|看过|看完|回来|出院|复查/.test(text)) {
      var TASK = [
        { k: ["电费"],
          s: "交电费我陪您走，一共四步，您自己点。\n钱从您自己的账户出，我不碰您的钱。",
          u: "/browse.html?k=pay", t: "交费四步" },
        { k: ["水费", "燃气", "煤气", "物业费"],
          s: "水费、燃气费、物业费都在同一页，我陪您走四步，您自己点。\n钱从您自己账户出。",
          u: "/browse.html?k=pay", t: "交费四步" },
        { k: ["话费", "充值", "手机没钱", "停机"],
          s: "充话费我陪您走，您自己点，钱从您自己账户出。",
          u: "/browse.html?k=pay", t: "交费四步" },
        { k: ["挂号", "预约", "看病"],
          s: "挂号我陪您走：先找医院公众号，再选科室和日子。\n您自己点，号是您的。",
          u: "/browse.html?k=reg", t: "挂号四步" },
        { k: ["叫车", "打车"],
          s: "叫车我陪您走：说去哪儿，核对车牌再上车。\n钱您自己付。",
          u: "/browse.html?k=car", t: "叫车四步" }
      ];
      for (var ti = 0; ti < TASK.length; ti++) {
        if (has(text, TASK[ti].k)) {
          out.text = TASK[ti].s;
          out.actions = [{ tool: "open_url",
                          params: { url: TASK[ti].u, title: TASK[ti].t } }];
          return out;
        }
      }
      // 问金额：不编数字。查不到就说查不到，给一条他自己能走的路。
      if (has(text, ["欠多少", "欠费", "余额还有", "还剩多少", "用了多少度", "用了多少电"])) {
        out.text = "这个数我查不到——表在供电公司那儿，我进不去，也编不出一个数来。\n要看真数：手机上的「网上国网」，或者打 95598 问一句。";
        return out;
      }
    }

    // 兜底
    out.text = "嗯，我听着呢。您慢慢说，不着急。";
    out.chips = ["我有点头晕", "有人说要给我转钱", "帮我记个事"];
    return out;
  }

  /* 小智那屋能替小包改名（「给小包改名叫豆豆」）。改完得落进同一份本地存储，
     不然进了小包那屋它还叫旧名 —— 老人会以为刚才那句话说岔了。
     读-改-写，绝不整个覆盖：那份 JSON 里还有领养时间、提醒、打卡记录。 */
  function syncElfName(nxt) {
    var want = nxt && nxt.elf_name;
    if (!want) return;
    try {
      var K = "ylzs_elf_v1";
      var o = null;
      try { o = JSON.parse(LS.get(K) || "null"); } catch (e) { o = null; }
      if (!o || !o.adoptedAt) return;          // 还没领养，别写空壳
      if (o.nickname === want) return;
      o.nickname = want;
      LS.set(K, JSON.stringify(o));
    } catch (e) { /* 存储不可用就算了：名字只影响称呼，不该拦住对话 */ }
  }

  /* 一次对话请求。成功返回结构化结果，失败返回 null（交给上层换下一个地址或降级 mock）。 */
  async function tryChat(url, text, ctx) {
    try {
      var ctl = new AbortController();
      // 规则层一般 50ms 内回；但接了 MaaS 的机型可能要等模型，给到 6 秒再降级
      var t = setTimeout(function () { ctl.abort(); }, 6000);
      var r = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          session_id: SESSION,
          text: text,
          context: (function () {
            var c = {};
            for (var k in (ctx.raw || {})) c[k] = ctx.raw[k];
            /* 首次欢迎页填的称呼要跟着每次请求走（2026-11-24）。
               后端 social.inspect 从 ctx["social_name"] 读它，
               不传的话小智永远叫「您」，老人白填一遍。 */
            var cm = LS.get("ylzs_callme");
            if (cm) c.social_name = cm;
            return c;
          })()
        }),
        signal: ctl.signal
      });
      clearTimeout(t);
      /* 2026-12-01 改：把「这个地址不存在」和「网太慢/断了」分开。
         原来两种情况都 return null，上层就会把第二个地址再试一遍 ——
         于是网络一慢，老人要干等 **6 秒 + 6 秒**。
         用户实测「起码五六秒才给出回答」，一半是这么来的。
         现在只有 404/405 这种「这个地址没有」才返回 __retry，
         超时和断网直接算这笔失败，交给本地兜底立刻出声。 */
      if (!r.ok) return (r.status === 404 || r.status === 405) ? { __retry: true } : null;
      var d = await r.json();
      /* 后端返回的是 replies[0].final_text / replies[0].options，
         不是顶层的 final_text / chips。两种结构都要吃得下，
         否则接上真接口时气泡是空的（2026-11-16 联调实测）。 */
      var r0 = (d.replies && d.replies[0]) || {};
      var said = d.final_text || r0.final_text || r0.text || d.text || "";
      if (!said) return null;
      syncElfName(d.next_context);
      /* 对话里改称呼（「以后叫我桂兰」）也要落回本地（2026-11-24）。
         不落的话，下一次请求前端又把欢迎页填的旧称呼盖回去，
         老人会发现「刚说过它又叫错了」。 */
      try {
        var nm2 = d.next_context && d.next_context.social_name;
        if (nm2 && String(nm2).trim()) {
          localStorage.setItem("ylzs_callme", String(nm2).trim());
          // 小包也得跟着改口，不然它一个人还叫旧称呼
          if (window.YL && YL.elf && YL.elf.adopted && YL.elf.adopted()) {
            YL.elf.write({ callMe: String(nm2).trim() });
          }
        }
      } catch (e) {}
      return {
        text: said,
        chips: (d.chips && d.chips.length) ? d.chips : (r0.options || []),
        // 依据（2026-11-24）：只有常识库那一条会带，结构见 v2api/factbook.py
        src: r0.src || null,
        notice: d.notice || "",
        raw: d.next_context,
        actions: d.actions || [],
        /* 小包要不要补一句（2026-11-24）。后端 elfsay.py 按「重要信息必辅助 +
           三轮一次」算好，前端只负责显示或不显示 —— 判据放前端会判不准，
           放后端才能跨轮次计数。 */
        elfSay: d.elf_say || "",
        /* 小窗信号（2026-12-11）：后端只给三个值 —— ask 在问、yes 答应了、no 不要。
           网页端只认 yes（真开浮层），ask 不动作（还在问话，等老人答）。
           判词全在后端：前端再判一遍就是第二套真源，两边不一致时
           老人听见要开、屏幕没开。 */
        pip: r0.pip || ""
      };
    } catch (e) {
      return null;
    }
  }

  /* 真实后端优先，失败降级 mock。
     先走 v2 后端（自带急症前哨 + 社区数据，部署在 8011），404 再退到主线 /api/chat。
     这样同一份前端既能接 v2api，也能接主线，换后端不用改前端。
     **2026-12-01 改**：只有 v2 那条「地址不存在」才去试主线；
     超时、断网一律不再试第二个 —— 那等于让老人多等一轮超时。 */
  async function reply(text, ctx) {
    if (location.protocol.indexOf("http") === 0) {
      var got = await tryChat(API + "/api/v2/chat", text, ctx);
      if (got && got.__retry) got = await tryChat(API + "/api/chat", text, ctx);
      if (got && !got.__retry) return got;
    }
    await sleep(420);
    return mockReply(text, ctx);
  }

  /* ── 4. ChatInput：全产品唯一输入框组件 ────────────────────
     五处共用：小智对话 / 小精灵对话 / 发帖 / 回应 / 我提的意见。
     差别只有两个参数：showQuick（是否显示上方气泡行）、placeholder。 */

  /* 录音 → 16k/16bit 单声道 WAV。华为云 SIS 一句话识别只吃 pcm/wav 这类裸音频，
     浏览器录出来的是 webm/opus，服务器上又没有 ffmpeg（1 核 1G 装不动），
     所以在浏览器里就转好，后端拿到直接送 SIS。 */
  function toWav(chunks, inRate) {
    var i, total = 0;
    for (i = 0; i < chunks.length; i++) total += chunks[i].length;
    var all = new Float32Array(total), off = 0;
    for (i = 0; i < chunks.length; i++) { all.set(chunks[i], off); off += chunks[i].length; }

    var ratio = inRate / 16000;          // 手机常见 48k / 44.1k，都要落到 16k
    var n = Math.max(1, Math.floor(total / ratio));
    var pcm = new Int16Array(n);
    for (i = 0; i < n; i++) {
      var pos = i * ratio, j = Math.floor(pos), frac = pos - j;
      var a = all[j] || 0, b = (j + 1 < total ? all[j + 1] : a);
      var s = a * (1 - frac) + b * frac; // 线性插值，抗一点点混叠
      s = s < -1 ? -1 : (s > 1 ? 1 : s);
      pcm[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }

    var buf = new ArrayBuffer(44 + pcm.length * 2), v = new DataView(buf);
    function wstr(o, str) { for (var k = 0; k < str.length; k++) v.setUint8(o + k, str.charCodeAt(k)); }
    wstr(0, "RIFF"); v.setUint32(4, 36 + pcm.length * 2, true); wstr(8, "WAVE");
    wstr(12, "fmt "); v.setUint32(16, 16, true); v.setUint16(20, 1, true); v.setUint16(22, 1, true);
    v.setUint32(24, 16000, true); v.setUint32(28, 32000, true); v.setUint16(32, 2, true); v.setUint16(34, 16, true);
    wstr(36, "data"); v.setUint32(40, pcm.length * 2, true);
    new Int16Array(buf, 44).set(pcm);
    return new Blob([buf], { type: "audio/wav" });
  }

  /* base64 要分块。整段 200KB 一次性 apply 会爆调用栈（RangeError），
     而这个错误只在大段录音时出现，很难查。 */
  function b64(bytes) {
    var s = "", CH = 0x8000;
    for (var i = 0; i < bytes.length; i += CH) {
      s += String.fromCharCode.apply(null, bytes.subarray(i, i + CH));
    }
    return btoa(s);
  }

  /* 输入行：左侧一个切换键，右侧一个发送键。
     ——2026-11-18 用户定稿的形态：
        · 左侧切换键：点一下变「按住说」，再点一下变回输入框（不是一个独立按钮占右边）
        · 右侧只有「发送」，不再有第二个「按住说」
     ——原来松手会把一句写死的「我今天头晕，一起身就晕」发出去，无论老人说什么
       都是这句。桩数据在演示里会被评委当场戳穿，已彻底删除。
       现在的路径：真录音 → 16k WAV → /api/v2/asr（华为云 SIS 一句话识别，
       北京四支持四川话/粤语/上海话）→ 文字回填输入框，老人看一眼再发。
     ——硬约束：浏览器只在 https 或 localhost 下给麦克风。现在是 http://公网IP，
       navigator.mediaDevices 是 undefined。这种情况下明确告诉老人用输入法自带的
       小话筒（华为小艺输入法的语音键本身支持方言），绝不假装听懂了。 */

  /* ── 4. 输入行（全产品唯一组件，2026-11-19 重做）─────────────
     结构：[输入框] [🎤｜发送] [＋]
       右起第一 = 语音键，三种脸：
         🎤     按住说话，说话时波形跳动，松手把话变成文字填进输入框
         发送   输入框里已经有字（自己打的，或者刚转好的文字）→ 点一下发出去
         正在说… 小智正在播报 → 点一下让它闭嘴
       最右 = 功能面板键，点开是相册/拍照/打电话/文件/位置五格。
     老人真正会用的路径只有两条：按住说、点发送。这两个键占掉了最外侧两个位置，
     中间那个长长的输入框反而是给子女帮老人打字用的。 */
  function ChatInput(host, opt) {
    opt = opt || {};
    var wrap = el("div", "composer");
    /* 纯语音模式（2026-12-10，给打电话页用）。
       用户原话：「打电话页面就不要键盘了，直接留语音输入就可以，
       注意需要有说话时需有波形跳动的 UI 提示。」
       做法：输入框照旧建（下面一堆逻辑要用它存转出来的字），但不挂到页面上；
       页面上只有一颗话筒和上面一排随声音起伏的条。 */
    if (opt.voiceOnly) wrap.classList.add("voiceonly");

    var input = el("input");
    input.type = "text";
    input.placeholder = opt.placeholder || "说一句";
    input.setAttribute("aria-label", "输入内容");

    /* 话筒用内联 SVG。原来写的是 🎤 表情，手机上没有表情字体时会变成一个
       空方块 —— 老人认不出那是什么键，按下去没反应也不知道是自己错了。 */
    var ICON_MIC = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<rect x="9" y="2.6" width="6" height="11" rx="3" fill="currentColor"/>' +
      '<path d="M5.7 11.5a6.3 6.3 0 0 0 12.6 0" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '<path d="M12 17.9v3.5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '</svg>';

    var vbtn = el("button", "vbtn");
    vbtn.type = "button";
    vbtn.innerHTML = ICON_MIC;
    vbtn.setAttribute("aria-label", "按住说话，松开变成文字");

    /* 最右那颗「＋」只有小智页需要（相册/拍照/打电话/文件/位置）。
       小包页不要它：2026-12-01 用户真机反馈「小包的加号菜单毫无用处，无法点击」——
       小包页没有 onMenu 回调，那颗键点下去 aria-expanded 会变、面板却不出来，
       老人只会以为手机坏了。所以给小包页留了 opt.more === false，直接不建这颗键，
       输入框自然撑满整行（.composer 是 flex，input 是 flex:1），风格不变。 */
    var mbtn = null;
    if (opt.more !== false && !opt.voiceOnly) {
      mbtn = el("button", "mbtn", "＋");
      mbtn.type = "button";
      mbtn.setAttribute("aria-label", "更多功能");
      mbtn.setAttribute("aria-expanded", "false");
    }

    /* 波形（2026-12-10）。七根条，中间高两头低，像一口气说出来的一道声浪。
       高度由真实音量驱动（下面 onaudioprocess 里算），不是固定动画 ——
       老人对着手机说话，条子跟着他声音走，他才信「机器在听」。 */
    var bars = null;
    if (opt.voiceOnly) {
      bars = el("div", "wavebars");
      bars.id = "wavebars";
      bars.setAttribute("aria-hidden", "true");   // 只是装饰，读屏不必念
      for (var bi = 0; bi < 7; bi++) bars.appendChild(el("i"));
      wrap.appendChild(bars);
    }

    /* 发送只有一个入口：输入框里有字，话筒键当场变成「发送」（2026-11-21 定稿）。
       中间试过在输入框右端常驻一颗小发送键，真机上一看就否了 ——
       那颗键只有 62 宽、字号 17，老人的手指根本瞄不准；而且要在一行里
       挤出输入框 + 话筒 + 加号 + 发送四样，输入框只剩两三个字宽。
       现在它不占任何额外宽度：整颗 58 高的键变成橘色「发送」，字 28 号；
       点完 send() 立刻清空输入框并重画，马上变回话筒。 */
    if (!opt.voiceOnly) wrap.appendChild(input);
    wrap.appendChild(vbtn);
    if (mbtn) wrap.appendChild(mbtn);
    host.appendChild(wrap);

    var rec = null;              // {ac, stream, src, proc, mute, chunks, rate, timer}
    var working = false;         // 识别请求还没回来
    var pressing = false;        // 手指还按着（和「录音器建好了」必须分开记）
    var speaking = false;        // 小智正在说话

    /* 波形的驱动（2026-12-10）。level 是这一小段的音量峰值（0～1）。 */
    function wave(level) {
      if (!bars) return;
      /* 手机话筒收进来的老人说话声，峰值多在 0.02～0.35 之间。
         乘 4 再夹住：小声也看得见条子在动，大声也不顶到天花板。 */
      var lv = Math.min(1, Math.max(0, level * 4));
      var ks = bars.children;
      for (var i = 0; i < ks.length; i++) {
        var mid = 1 - Math.abs(i - 3) / 3.4;     // 中间那根最高，两头最矮
        ks[i].style.height = Math.round(6 + lv * 34 * (0.4 + mid * 0.6)) + "px";
      }
    }

    function paint() {
      vbtn.classList.remove("sending", "speaking", "rec");
      if (bars && !rec) bars.classList.remove("on");   // 不说话了，波形收起来
      if (rec) {
        vbtn.classList.add("rec");
        if (opt.voiceOnly) {
          /* 纯语音模式：按键只写「正在听」，波形在那排条上跳（不挤在按钮里）。 */
          vbtn.textContent = "正在听…";
          if (bars) bars.classList.add("on");
          vbtn.setAttribute("aria-label", "正在听，松手就停");
          return;
        }
        vbtn.innerHTML = "";
        var w = el("span", "wave");
        for (var i = 0; i < 4; i++) w.appendChild(el("i"));
        vbtn.appendChild(w);
        vbtn.setAttribute("aria-label", "正在听，松手就停");
        return;
      }
      if (speaking && opt.voiceOnly) {
        /* 2026-12-11 真机反馈：小智一开口，输入框右边那颗话筒就变成
           「正在说…」并高亮，老人的理解是「这会儿不让说话」，他想插话
           也不敢按 —— 可那颗键正是他唯一能开口的地方。
           所以对话页不再改这颗键的脸：它永远是话筒（有字就是发送），
           播报中按住它就是「先让它闭嘴，再听我说」（见 startRec）。
           要停播报的入口还在，就在每条消息右边那颗喇叭上，
           正在念的那条是绿的，再点一下就是停。
           通话页（voiceOnly）保留这个面孔：那一页除了它没有别的键。 */
        vbtn.classList.add("speaking");
        vbtn.textContent = "正在说…";
        vbtn.setAttribute("aria-label", "点一下让小智别说了");
        return;
      }
      if (working) {
        vbtn.textContent = "识别中";
        vbtn.setAttribute("aria-label", "正在把您的话变成字");
        return;
      }
      /* 有字 → 这颗键此刻就是发送键。
         放在最后判：录音中、播报中它另有面孔，
         不能因为输入框里还留着字，就把「停止播报」这个功能抢走。
         纯语音模式不设这个面孔：那里没有键盘，字是转写来的，
         中途闪一下「发送」老人会以为还要再按一次才发。 */
      if (!opt.voiceOnly && input.value.trim().length > 0) {
        vbtn.classList.add("sending");
        vbtn.textContent = "发送";
        vbtn.setAttribute("aria-label", "发送这句话");
        return;
      }
      if (opt.voiceOnly) {
        vbtn.innerHTML = ICON_MIC + '<span class="lbl">按住说话</span>';
        vbtn.setAttribute("aria-label", "按住说话，松开就发出去");
        return;
      }
      vbtn.innerHTML = ICON_MIC;
      vbtn.setAttribute("aria-label", "按住说话，松开变成文字");
    }

    function send() {
      var v = input.value.trim();
      if (!v) { toast(host, "先说一句，再发出去"); return; }
      input.value = "";
      paint();
      opt.onSend && opt.onSend(v);
    }

    input.addEventListener("input", paint);
    input.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); send(); }
    });

    /* ── 语音：按住录，松手转文字 ─────────────────────────── */
    function micBlocked() {
      /* 浏览器只在 https 或 localhost 下给麦克风。
         线上是 http://公网IP，这里必然是 true —— 必须说实话，
         不能让老人一直按、一直没反应，以为是自己声音小。 */
      return !(navigator.mediaDevices && navigator.mediaDevices.getUserMedia);
    }

    function stopRec(silent) {
      pressing = false;
      if (!rec) return;
      clearTimeout(rec.timer);
      try { rec.proc.disconnect(); } catch (e) {}
      try { rec.src.disconnect(); } catch (e) {}
      try { rec.mute.disconnect(); } catch (e) {}
      try { rec.stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e) {}
      try { rec.ac.close(); } catch (e) {}
      var box = rec;
      rec = null;
      paint();
      if (silent) return;
      sendVoice(toWav(box.chunks, box.rate));
    }

    async function startRec(e) {
      /* 2026-11-24 手机实测：手机点「发送」一点反应都没有，电脑上是好的。
         根因就在这一行 —— 原来第一句就 preventDefault()。
         这颗键有两个身份（没字时是话筒、有字时是发送），手指一落到它上面，
         默认行为先被取消掉，浏览器就不再补发那个 click 事件，
         于是 send() 永远等不到这一次点击。
         电脑上看着正常，是因为 mousedown 的 preventDefault 不拦 click，
         只有 touchstart 会拦 —— 所以这个 bug 只在手机上出现，本地怎么测都没事。
         改法：确认「这一下真是要录音」之后才拦默认行为，有字时什么都不碰。 */
      if (working || rec) return;
      if (input.value.trim()) return;          // 有字 = 这次是发送，不干预默认行为
      if (e && e.cancelable) e.preventDefault();
      /* 播报中还按话筒（2026-12-11 真机）：先让它闭嘴，再听他说。
         原来这里是 `|| speaking` 直接 return —— 按下去一点反应都没有，
         老人以为手机坏了。也不能一边念一边录：录进去的是它自己的声音，
         识别出来就成了「自己跟自己说话」。 */
      if (speaking) { opt.onStopSpeak && opt.onStopSpeak(); }
      if (micBlocked()) {
        /* 纯语音模式下没有输入框可指，也就不能说「点输入框用键盘上的小话筒」——
           那会把他指到一处不存在的地方。 */
        if (opt.voiceOnly) {
          toast(host, "这个网址浏览器不给麦克风（要用 https 打开）。换成 https 的网址，就能按住说话了。", 5200);
        } else {
          toast(host, "这个网址浏览器不给麦克风（要 https）。点输入框，用键盘上的小话筒说。");
          input.focus();
        }
        return;
      }
      pressing = true;
      try {
        var stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true }
        });
        if (!pressing) {                       // 等授权这几百毫秒里手指已经松了
          try { stream.getTracks().forEach(function (t) { t.stop(); }); } catch (e0) {}
          return;
        }
        var AC = window.AudioContext || window.webkitAudioContext;
        var ac = new AC();
        var src = ac.createMediaStreamSource(stream);
        var proc = ac.createScriptProcessor(4096, 1, 1);
        /* 必须接到 destination 才会持续回调，但直连会把话筒声音放出来（啸叫），
           中间串一个 0 增益的 GainNode。 */
        var mute = ac.createGain();
        mute.gain.value = 0;
        var chunks = [];
        proc.onaudioprocess = function (ev) {
          var ch = ev.inputBuffer.getChannelData(0);
          chunks.push(new Float32Array(ch));
          /* 顺手算一个峰值喂给波形：说话才跳，不说话就贴底。
             每隔 24 个点取一个 —— 4096 点全扫一遍在老年机上会掉帧。 */
          if (bars) {
            var peak = 0;
            for (var k = 0; k < ch.length; k += 24) {
              var av = ch[k] < 0 ? -ch[k] : ch[k];
              if (av > peak) peak = av;
            }
            wave(peak);
          }
        };
        src.connect(proc); proc.connect(mute); mute.connect(ac.destination);
        rec = { ac: ac, stream: stream, src: src, proc: proc, mute: mute, chunks: chunks, rate: ac.sampleRate };
        rec.timer = setTimeout(function () { stopRec(); }, 20000);   // 兜底：最多 20 秒
        paint();
      } catch (err) {
        rec = null; pressing = false; paint();
        // 拒绝过一次之后，浏览器不会再弹授权框（老人会以为「按了没反应」）。
        // 唯一的出路在地址栏那个锁里，必须把位置说清楚，否则他这辈子都调不回来。
        toast(host, "麦克风被挡住了。点地址栏左边的锁（或者那个小图标），"
                    + "把「麦克风」改成允许，再按住说话。", 5200);
      }
    }

    async function sendVoice(blob) {
      working = true; paint();
      try {
        var buf = await blob.arrayBuffer();
        /* 2026-12-12：这里原来只传 audio 和 fmt —— 设置页那个「方言」开关
           从头到尾没被发出去过，后端永远走 auto。老人在设置里挑了「四川话」，
           界面显示选中，识别却还是先按普通话来 —— 一个开关加五个选项，
           实际一个都没接上（记忆里那条「开关＋两个数字≠功能」）。
           现在真带上：auto 就交后端依次试，挑定了就只用那一个。 */
        var dia = "";
        try { dia = LS.get("ylzs_dialect") || "auto"; } catch (e0) { dia = "auto"; }
        var r = await fetch(API + "/api/v2/asr", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            audio: b64(new Uint8Array(buf)), fmt: "wav", dialect: dia || "auto"
          })
        });
        var d = null;
        try { d = await r.json(); } catch (e2) { d = null; }
        if (!r.ok || !d) {
          toast(host, (d && (d.detail || d.message)) || "语音识别没通，您先打字");
          return;
        }
        var t = (d.text || "").trim();
        if (!t) { toast(host, "没听清，您再说一遍"); return; }
        /* 识别结果先回填，让老人看一眼再发。
           直接替老人发出去，识别错一个字就把整句话的意思说歪了。 */
        input.value = t;
        toast(host, "听清了。看看对不对，对就点「发送」。");
      } catch (err) {
        toast(host, "语音识别没通，您先打字");
      } finally {
        working = false; paint();
        input.focus();
      }
    }

    ["mousedown", "touchstart"].forEach(function (ev) {
      vbtn.addEventListener(ev, startRec, { passive: false });
    });
    ["mouseup", "touchend", "touchcancel"].forEach(function (ev) {
      vbtn.addEventListener(ev, function () { stopRec(); });
    });
    vbtn.addEventListener("mouseleave", function () { stopRec(); });

    // 点一下：播报中就闭嘴；有字就发；什么都没有就教一句
    vbtn.addEventListener("click", function (e) {
      if (rec) { e.preventDefault(); stopRec(); return; }   // 老安卓会补发一个 click
      if (speaking) { opt.onStopSpeak && opt.onStopSpeak(); return; }
      if (input.value.trim()) { send(); return; }
      if (!micBlocked() && !working) {
        var told = "";
        try { told = window.localStorage.getItem("ylzs_mic_told") || ""; } catch (e0) {}
        if (!told) {
          toast(host, "按住这个话筒说话。手机会问能不能用麦克风，点「允许」。", 4200);
          try { window.localStorage.setItem("ylzs_mic_told", "1"); } catch (e1) {}
        } else {
          toast(host, "按住这个话筒，说完松手");
        }
      }
    });

    if (mbtn) {
      mbtn.addEventListener("click", function () {
        var open = mbtn.getAttribute("aria-expanded") !== "true";
        mbtn.setAttribute("aria-expanded", String(open));
        opt.onMenu && opt.onMenu(open);
      });
    }

    paint();

    var api = {
      focus: function () { input.focus(); },
      el: wrap,
      /* 播报开始/结束由页面通知，按钮跟着变「正在说…」 */
      setSpeaking: function (on) { speaking = !!on; paint(); },
      /* 直接发一句话（2026-12-10）。
         纯语音模式下没有输入框可打，但「转出来的字要发出去」这条路仍然要有 ——
         语音识别拿到结果时走的就是它。页面和自动化校验都通过 #composer.__api 取。 */
      sendText: function (t) {
        var v = String(t == null ? "" : t).trim();
        if (!v) return false;
        input.value = v;
        send();
        return true;
      },
      closeMenu: function () {
        if (!mbtn) return;                       // 小包页没有这颗键，什么都不用收
        mbtn.setAttribute("aria-expanded", "false");
        opt.onMenu && opt.onMenu(false);
      }
    };
    /* 句柄挂在容器上，不挂 window：容器没了，句柄跟着没了，不存在悬空引用。 */
    wrap.__api = api;
    return api;
  }

  function toast(host, text, ms) {
    var t = host.querySelector(".toast");
    if (!t) { t = el("div", "toast"); host.appendChild(t); }
    t.textContent = text;
    t.classList.add("on");
    clearTimeout(t._h);
    // 长句子 1.8 秒看不完（2026-11-28 加了「点锁」那条），给个可选时长
    t._h = setTimeout(function () { t.classList.remove("on"); }, ms || 1800);
  }

  window.YL.ChatInput = ChatInput;
  window.YL.toast = toast;
  window.YL.reply = reply;

  /* ── 防骗常识（小智页按天推一条，小精灵页整本）─────────────────
     为什么放在这里而不是写进后端：这些是固定文案，不随对话变化，
     放前端零延迟、不占模型调用；小精灵页和对话页读的是同一份，
     不会出现「页面说的和推的对不上」。
     类型取自国家反诈中心（96110）公布的高发骗局，不是编的。
     short 是一句话（推在对话里），full 是多说两句（小精灵页展开）。 */
  /* ── 办事各场景的步骤（全站唯一一份，2026-12-11）───────────────
     原来只写在 browse.html 里。现在对话页的「陪您办」小窗也要用同一套步骤 ——
     两处各写一份，早晚会一天对不上（这边改了措辞，那边还是老话）。
     所以搬到 app.js，browse.html 与小窗都读 window.YL.SVC。
     每一步：b 标题、s 说明、say 小智念的那句；secret=true 的那一步闭嘴 ——
     这条不是装饰，是隐私底线（输密码的时候它不许听）。
     改这里的任何一个字，都要跑 deploy/check_ui.js 里「办事步骤」那一组：
     判据是「四步、每步都有 b/s/say」，少一样当场红。 */
  window.YL.SVC = {
    SITE: {
      pay: { name: "网上国网", host: "95598.cn", tip: "认准这个域名，别的都别点" },
      reg: { name: "医院官方公众号", host: "微信里搜医院全名", tip: "认准有蓝色认证标的那一个" },
      car: { name: "打车软件", host: "手机上原来的那个", tip: "别扫路边卡片上的码" },
      /* 2026-12-11 加的公交。官方地址只写核实过的三家：
         高德 amap.com、车来了 chelaile.net.cn、百度地图 map.baidu.com。 */
      bus: { name: "高德地图 / 车来了", host: "www.amap.com", tip: "应用商店搜名字，认准图标" }
    },
    /* 本地这几步只是**断网时的占位**。真正念的那一份只在 v2api/service.py 里，
       browse.html 进来就问 /api/v2/service/plan 要现行的做法，拿到就换掉。
       TITLE / PICK（旧的三格目录）2026-12-11 已删：那三格用户明确否掉了，
       留着就是让下一个人再去读一遍死数据。 */
    STEPS: {
      pay: [
        { b: "打开「网上国网」", s: "在微信里搜「网上国网」，或者手机应用商店里下", say: "先在微信里搜「网上国网」，认准 95598 那个。" },
        { b: "找「户号」", s: "旧的电费单子上，户号一般是 10 位数字", say: "户号就在旧账单上，十位数字。找不着就问我。" },
        { b: "输户号，点查询", s: "核对户名和欠费金额，不对就先别付", say: "查到金额先看清楚户名，不是自己家就别付。" },
        { b: "输入支付密码", s: "这一步只有您自己知道，小智不看也不记", say: "这一处要输密码，我闭上嘴，您自己来。", secret: true }
      ],
      reg: [
        { b: "找到医院公众号", s: "微信里搜医院全名，认准蓝色认证标", say: "微信里搜医院全名，有蓝标那个才是真的。" },
        { b: "选科室", s: "拿不准就挂「内科」，先把人看上", say: "不知道挂哪个科，就先挂内科。" },
        { b: "选日期和时段", s: "上午人少一些，记得带上医保卡", say: "选上午，人少。医保卡别忘了。" },
        { b: "确认取号并截图", s: "截一张图存相册，到院好找", say: "取完号截个图，存相册里。" }
      ],
      car: [
        { b: "打开打车软件", s: "用手机上原来那个，别装新的", say: "就用您手机上原来那个打车软件。" },
        { b: "输入目的地", s: "可以直接说地址，说不清就说附近的大店", say: "说目的地就行，说不清就说旁边那家大超市。" },
        { b: "核对车牌再上车", s: "车牌号、司机姓氏，对上了再开门", say: "车牌和姓氏都对上再上车。" },
        { b: "付款设置", s: "免密支付这类设置，小智不看", say: "付款设置这一处我不看，您自己决定。", secret: true }
      ]
    }
  };

  window.YL.ANTI_TIPS = [
    {
      short: "有人打电话说您涉案，让把钱转到「安全账户」",
      full: "公安不会在电话里办案，也没有「安全账户」这种说法。听到「涉案」「冻结」「转到我这儿保管」，直接挂掉，然后拨 110 或 96110 问一句。"
    },
    {
      short: "有人说手机丢了、换号了，急着跟您借钱",
      full: "凡是自称儿女、亲戚、老同事，用新号码要钱的，先打他原来的号核实。打不通就先别转，问一句只有你们俩知道的事。"
    },
    {
      short: "有人说您快递丢了要赔钱，让您加微信、报验证码",
      full: "验证码给谁都不能说，它是您银行卡的最后一道门。让人「共享屏幕」等于把手机递到对方手里，钱怎么没的您都看不见。"
    },
    {
      short: "免费体检、专家义诊，量完血压就卖几千块的药",
      full: "先免费、后推销是最常见的一套。当场一分钱都别掏，把药盒拍张照，回家让儿女查一查有没有批号。"
    },
    {
      short: "有人说能帮您补发养老金，但要先交手续费",
      full: "补贴、补发、退费，没有一项要先交钱。要您银行卡密码的，一定是骗子——工作人员不需要您的密码。"
    },
    {
      short: "刷单、点赞、看视频就能赚钱，先给几块再让垫钱",
      full: "前面返的几块钱是鱼饵，后面让您垫的那笔才是他要的。凡是先垫钱后返钱的活儿，全是骗。"
    },
    {
      short: "有人拉您进群，说保本高息、老师带单",
      full: "保本和高息不可能同时存在。这类 App 里的数字是假的，能取出来才叫钱；取不出来的那一刻，群也就解散了。"
    },
    {
      short: "扫码领鸡蛋、免费送礼，扫完手机就不对劲了",
      full: "陌生码可能直接装上木马，也可能把您拉进天天洗脑的群。只扫家里人当面给您的码。"
    }
  ];

  /* ── 4b. 语音播报（2026-11-19，全产品共用）──────────────────
     设置页选的音色和方言在这里生效。
     说清楚边界：手机自带的合成嗓子里，只有普通话和粤语是真正的两套读音，
     「河南话 / 四川话」在系统层面没有对应音色 —— 那两个选项影响的是
     「它听您说话」（送 SIS 的语种），不是「它说话的口音」。
     这一点在设置页里也写了一句，不糊弄。 */
  var SPEECH = (function () {
    var LANG = { mandarin: "zh-CN", henan: "zh-CN", sichuan: "zh-CN", cantonese: "zh-HK" };
    var WANT = {
      female: ["xiaoxiao", "huihui", "tingting", "meijia", "yaoyao", "女", "female"],
      male: ["yunxi", "yunjian", "kangkang", "yunyang", "男", "male"]
    };
    var cur = null;        // 正在念的那句
    var timer = null;      // 排到下一轮念的定时器
    /* 2026-12-11：分段之后，按下停止必须让"还在排队的那几段"自己退场。
       只在当前这句上做标记不够 —— 取消会让 onend 迟到，
       迟到的那一下就顺手把下一段念出去了。 */
    var gen = 0;

    function synth() {
      try { return window.speechSynthesis || null; } catch (e) { return null; }
    }
    /* 有些安卓机第一次取到的 voices 是空数组，晚 200ms 才填上。
       voiceschanged 触发时把当前这句重念一遍不现实，所以这里只做一次预热读取。 */
    function warm() {
      var s = synth();
      if (s && s.getVoices) { try { s.getVoices(); } catch (e) {} }
    }
    function allVoices() {
      var s = synth();
      try { return s ? (s.getVoices() || []) : []; } catch (e) { return []; }
    }
    function pick(tone) {
      var list = allVoices();
      var want = WANT[tone] || WANT.female;
      for (var i = 0; i < want.length; i++) {
        for (var j = 0; j < list.length; j++) {
          var name = (list[j].name || "").toLowerCase();
          if (name.indexOf(want[i]) >= 0) return list[j];
        }
      }
      return null;
    }
    /* ── 服务端合成兜底（2026-12-01，用户真机实测之后加的）──────────
       现象：用户手机上 `window.speechSynthesis` 是 undefined，
       所以每次点喇叭只弹一句「这个浏览器不能朗读。您换手机自带的浏览器试试」。
       可他已经用的是手机浏览器 —— 一个老人不会为了听一句话去换浏览器，
       这句话在我们的场景里等于「此功能不可用」。

       改法：自带合成用不了（或者用得了却不响）→ 向 /api/v2/tts 要一段 mp3，
       用 <audio> 放。这样「能念出来」不再取决于手机装了什么浏览器。

       为什么还要留着自带合成：它零延迟、不花流量，好浏览器上体验明显更好。
       只有在它不行的时候才付那半拍延迟，这笔账是划算的。
       一旦切过去就记在 localStorage 里，别每句话都先哑一次再换路。 */
    var remoteOn = LS.get("ylzs_tts_remote") === "1";
    var raudio = null;
    var rSeq = 0;      // 远端播放的「这一轮」编号：stop 之后，迟到的分段自己退场

    /* ── 把一段话切成「可以先念出去的几口」（2026-12-05 晚，拍板②）──
       只给远端合成用，本地合成**故意不切**：
         · 本地 speechSynthesis 是边合成边出声，第一个字两百毫秒内就出来，
           本来就没有「等」；
         · 切开以后每段都要重新起调，一句完整的话会念成一节一节——
           这是退步，不是为了流畅。
       远端不一样：它要**整段**合成完才返回一个 mp3，话越长等得越久。
       切成句子后，第一句先回来就先出声，后面的边念边合成。

       切点只认标点，不按字数硬切 —— 硬切会把「我闺女」切成「我闺／女」。
       单段目标 24 字（念完约 5 秒），过长的再在逗号处断。
       短于 8 字不单独成段：「好。」单念一声像打断，不像说话。 */
    function splitSay(text, min, max) {
      min = min || 8;
      max = max || 24;
      var src = String(text == null ? "" : text).replace(/\s+/g, "");
      if (!src) return [];

      // ① 按句末标点断，标点跟着前一段走（念的时候那一顿才对）
      var raw = [], buf = "";
      for (var i = 0; i < src.length; i++) {
        var ch = src.charAt(i);
        buf += ch;
        if (/[。！？；!?;]/.test(ch)) { raw.push(buf); buf = ""; }
      }
      if (buf) raw.push(buf);

      // ② 还是太长的，在逗号、顿号处再断
      var mid = [];
      for (var j = 0; j < raw.length; j++) {
        var s = raw[j];
        if (s.length <= max) { mid.push(s); continue; }
        var acc = "";
        for (var k = 0; k < s.length; k++) {
          var c = s.charAt(k);
          acc += c;
          if (/[，、：]/.test(c) && acc.length >= min) { mid.push(acc); acc = ""; }
        }
        if (acc) mid.push(acc);
      }

      // ③ 太短的并到前一段（最后一段短就并到后面去不了，留着自己念）
      var out = [];
      for (var m = 0; m < mid.length; m++) {
        if (out.length && (out[out.length - 1].length < min || mid[m].length < min)) {
          out[out.length - 1] += mid[m];
        } else {
          out.push(mid[m]);
        }
      }
      return out;
    }
    function stopRemote() {
      rSeq++;                     // 让还在排队的下一段自己退场
      if (!raudio) return;
      try { raudio.pause(); } catch (e) {}
      try { raudio.removeAttribute("src"); } catch (e) {}
      raudio = null;
    }

    function sayRemote(body, hooks) {
      stopRemote();
      var my = rSeq;
      /* 快慢跟着设置走：服务端认 -500~500 的整数。
         一定要写进 URL 里（而不是等 body 传参）—— 这个地址是直接当
         <audio src> 用的，而且被浏览器缓存一天；不换 URL，
         老人改完「慢一点」听到的还是昨天缓存的那一版，等于没改。 */
      var spd = LS.get("ylzs_speed") || "mid";
      var sp = spd === "slow" ? -200 : (spd === "fast" ? 150 : 0);
      /* 小包说话再慢一档（2026-12-05）。语速是它和小智唯一听得出来的区别 ——
         音色实测只有一种（五个参数字节数全同），所以「谁在说话」全靠这个。
         40 是经验值：比小智慢一点，又不至于让人等得以为卡住了。 */
      if (hooks.slow) sp -= 40;

      /* 分段播放（2026-12-05 晚，拍板②）。理由写在 splitSay 上面：
         远端是整段合成，切句以后第一句先回来就先出声。
         只切一段时走的还是老路 —— 多一个请求头不值得。 */
      var parts = splitSay(body);
      if (!parts.length) { hooks.onend && hooks.onend(); return false; }

      var i = 0, done = false, started = false;
      function finish() {
        if (done) return;
        done = true;
        raudio = null;
        hooks.onend && hooks.onend();
      }
      function playOne() {
        if (done || my !== rSeq) return;     // 被人按了停止，后面的段不再出声
        if (i >= parts.length) { finish(); return; }

        var seg = parts[i++];
        var a;
        try { a = new Audio("/api/v2/tts?t=" + encodeURIComponent(seg.slice(0, 200)) + "&s=" + sp); }
        catch (e) { finish(); return; }
        raudio = a;

        var segDone = false;
        function nextSeg() {
          if (segDone) return;
          segDone = true;
          playOne();
        }
        a.onplaying = function () {
          // onstart 只报第一次 —— 第二段开头不该再弹一次「开始念了」
          if (started) return;
          started = true;
          hooks.onstart && hooks.onstart();
        };
        a.onended = nextSeg;
        /* 真放不出来（服务端 501 没开通 / 网络断了）→ 只提醒一次，
           并且把 remote 关掉，免得以后每句话都白等一次。 */
        a.onerror = function () {
          if (my !== rSeq) return;
          remoteOn = false;
          LS.set("ylzs_tts_remote", "0");
          finish();
          toast(document.querySelector(".phone") || document.body,
                "这台手机放不出声音，字都在屏幕上，您慢慢看。");
        };
        var pr = null;
        try { pr = a.play(); } catch (e) { pr = null; }
        if (pr && pr.catch) {
          /* 浏览器拦了自动播放（老人还没点过页面）—— 这不算手机不行，
             别记成「用不了」，只是这一句没念成。 */
          pr.catch(function () { finish(); });
        }
        /* 兜底：音频既没报错也没播完（4G 卡住）→ 把界面松开。
           按段长算，不写死 12 秒：一段 4 秒的话，卡 12 秒等于让他干等三倍。
           下限 8 秒（4G 首包慢的时候真的会到五六秒）。 */
        setTimeout(function () {
          if (my !== rSeq || done || segDone) return;
          finish();
        }, Math.max(8000, seg.length * 900));
      }
      playOne();
      return true;
    }

    /* 串着念几句（2026-12-05 晚加）。
       为什么要它：`say` 每次开口都先 `stop()`，所以「小智说完、小包补一句」
       两句要是一起丢进来，后一句会把前一句掐掉 —— 老人只听见小包那句，
       小智刚说的话半个字没落地，屏幕上却已经写着两句。
       这个函数不抢：一句念完（onend）再念下一句，中间靠 90ms 的自然气口。
       和「流式」是一件事的两面 —— 前者让一句早点出声，这个让两句接得上。 */
    function speakAll(list, hooks) {
      hooks = hooks || {};
      var arr = [];
      for (var i = 0; i < (list || []).length; i++) {
        var one = String(list[i] == null ? "" : list[i]).trim();
        if (one) arr.push(one);
      }
      if (!arr.length) { hooks.onend && hooks.onend(); return false; }
      var k = 0;
      function step() {
        if (k >= arr.length) { hooks.onend && hooks.onend(); return; }
        var idx = k++;
        say(arr[idx], {
          onstart: idx === 0 ? hooks.onstart : null,
          onend: step,
          slow: idx > 0 ? hooks.slow : null,
          voice: idx > 0 ? hooks.voice : null
        });
      }
      step();
      return true;
    }

    function stop() {
      gen++;                       // 排队的段落看到号变了就自己退出
      cur = null;
      clearTimeout(timer);
      stopRemote();
      var s = synth();
      try { if (s) s.cancel(); } catch (e) {}
    }
    function say(text, hooks) {
      hooks = hooks || {};
      var body = String(text || "").replace(/\n+/g, "，").trim();
      if (!body) { hooks.onend && hooks.onend(); return false; }

      var s = synth();
      /* 没有这个对象 → 直接走服务端。以前这里是弹一句「换个浏览器」，
         那是把问题推给老人；现在自己想办法念出来。 */
      if (!s || remoteOn) return sayRemote(body, hooks);

      /* ── 本地合成也分段（2026-12-11 真机 ▍问题：念到一半自己停）──────
         原来这里**故意不切**，理由写在 splitSay 上面：本地是边合成边出声，
         切开以后每段重新起调，一句完整的话会念成一节一节。
         这个理由在台式机成立，在手机上不成立 —— 安卓的系统 TTS 对单条
         utterance 有长度上限，四行话念到一半就断，屏幕上的字还在，声音没了。
         老人不会想到「引擎有上限」，他只会以为自己手机坏了。
         分段是唯一能绕开这条上限的办法：每段重新开口，计时从零起。
         代价（段间多一次起调）换的是「一定念完」，这笔账必须这么算。
         max=26 不是拍的：26 字按 0.92 倍速约七秒，离各家引擎的断点还远；
         再长就会有人念不完，再短就一节一节太碎。 */
      var parts = splitSay(body, 10, 26);
      if (!parts.length) { hooks.onend && hooks.onend(); return false; }

      /* 这里踩过一个真坑：cancel() 和 speak() 挤在同一轮里，安卓 Chrome 会把
         新排进去的那句直接吞掉，表现就是「点了喇叭一点声音都没有」。
         隔 90 毫秒再念，实测稳定；代价只是按下去以后有一点点延迟，听不出来。 */
      stop();
      var myGen = gen;                 // 按下停止后，排队的段落靠它对暗号
      var idx = 0, allDone = false;

      function finishAll() {
        if (allDone) return;
        allDone = true;
        cur = null;
        hooks.onend && hooks.onend();
      }

      function speakSeg() {
        if (allDone || myGen !== gen) return;
        if (idx >= parts.length) { finishAll(); return; }
        var seg = parts[idx++];
        var isFirst = idx === 1;
        timer = setTimeout(function () {
          if (allDone || myGen !== gen) return;
          var u;
          try {
            u = new SpeechSynthesisUtterance(seg);
          } catch (e) {
            // 连话都造不出来，说明这浏览器确实不行，换服务端
            remoteOn = true;
            LS.set("ylzs_tts_remote", "1");
            allDone = true;
            sayRemote(body, hooks);
            return;
          }
          var dialect = LS.get("ylzs_dialect") || "mandarin";
          u.lang = LANG[dialect] || "zh-CN";
          /* 快慢（2026-12-04 晚加）。原来写死 0.92 —— 老人嫌快只能忍着。
             0.92 是「比标准略慢」的基准，slow 再压到 0.78，fast 抬到 1.06。
             为什么不干脆照设置页的数值给：自带合成认 0.1~10 的小数，
             华为云认 -500~500 的整数，两套单位不同，只能在各自那一侧换算，
             存的是 slow/mid/fast 三个词，不存数字 —— 存数字早晚会有人
             把 -200 塞进 u.rate（那是负数，浏览器直接不念）。 */
          var spd = LS.get("ylzs_speed") || "mid";
          u.rate = spd === "slow" ? 0.78 : (spd === "fast" ? 1.06 : 0.92);
          /* 小包再慢一点（2026-12-05，同 sayRemote 里那条注释）。
             乘 0.92 而不是再写一套 0.72/0.98：快慢是**一根轴**，
             设置页挪一格，两个角色一起挪，只是小包始终落后半步。 */
          if (hooks.slow) u.rate = Math.round(u.rate * 0.92 * 100) / 100;
          /* 音色：默认跟设置页走（小智的嗓子）。
             2026-11-22 加 hooks.voice —— 小精灵可以有自己的嗓子（它设置页里那一项），
             调用方传 "female"/"male" 就临时盖掉全局值。不改全局：
             小包换个音色不该把小智也换掉。 */
          var v = pick(hooks.voice || LS.get("ylzs_voice") || "female");
          // 音色和语种对不上就别硬套：粤语文本配普通话嗓子，读出来更怪
          if (v && (v.lang || "").slice(0, 2) === u.lang.slice(0, 2)) u.voice = v;

          var done = false;
          var started = false;
          function finish() {
            if (done) return;
            done = true;
            if (cur === u) cur = null;
            /* 被按了停止：这一段的 onend 会迟到，绝不能借它往下念。 */
            if (myGen !== gen) return;
            if (idx >= parts.length) finishAll();
            else speakSeg();
          }
          /* onstart 只报第一段：后面几段"开始念了"不该再通知界面一次 */
          u.onstart = function () {
            started = true;
            cur = u;
            if (isFirst) hooks.onstart && hooks.onstart();
          };
          u.onend = finish;
          u.onerror = finish;
          try {
            // 安卓 Chrome 会在念到一半时把自己挂成 paused，resume 一下才继续
            if (s.paused) s.resume();
            s.speak(u);
          } catch (e) { finish(); return; }

          if (isFirst) {
            /* 有的机型根本不触发 onstart。
               1.6 秒一个音都没出、而且 s.speaking 也是假，
               说明这台浏览器「有这个对象但根本不工作」（安卓定制浏览器常见）。
               光把界面松开没用 —— 老人还是什么都没听见，
               所以这一整句改用服务端念，并记下来，后面每句都走那条路。 */
            setTimeout(function () {
              if (done || myGen !== gen) return;
              if (started || s.speaking) return;
              remoteOn = true;
              LS.set("ylzs_tts_remote", "1");
              try { s.cancel(); } catch (e) {}
              allDone = true;
              cur = null;
              sayRemote(body, hooks);
            }, 1600);
          }
          /* 兜底：这段已经静了却一直没回调 onend（机型 bug）→ 当作念完，接下一段。
             按段长算，不写死：26 字的话念完要七八秒，卡太早会把好好的一句话截断。 */
          setTimeout(function () {
            if (done || myGen !== gen) return;
            if (s.speaking) return;      // 还在念就绝不打断
            finish();
          }, Math.max(8000, seg.length * 900));
        }, 90);
      }
      speakSeg();
      return true;
    }
    warm();
    return { say: say, stop: stop, all: speakAll, split: splitSay };
  })();
  window.YL.speak = SPEECH.say;
  window.YL.speakStop = SPEECH.stop;
  /* 串着念（2026-12-05 晚）：小智一句 + 小包一句，不互相掐。
     老代码里两个页面都是各调一次 speak，后一句会把前一句 stop 掉 ——
     屏幕上写着两句、耳朵里只听见一句，这种「看着有、听着没有」最难查。 */
  window.YL.speakAll = SPEECH.all;
  /* 切句单独露出来，只为让断言能直接调它（deploy/check_ui.js 里那几条）。
     产品里没人直接用它 —— 用的是 sayRemote 内部这一份。 */
  window.YL.splitSay = SPEECH.split;

  /* 页面一打开就把到服务器的连接建起来（TCP + TLS 握手一次做完）。
     为什么（2026-12-01）：老人第一次按住说话时，如果连接还是冷的，
     手机上这一次握手在 4G 里要 1–2 秒 —— 屏幕一点动静都没有，
     他就以为「没发出去」，再按住说一遍。
     打 health 是最轻的一次请求：不碰会话、不写库、不进算法层。
     失败也完全无所谓 —— 真发消息时照样会走正常流程。 */
  (function warmApi() {
    if (location.protocol.indexOf("http") !== 0) return;
    try { fetch(API + "/api/v2/health", { cache: "no-store" }).catch(function () {}); }
    catch (e) {}
  })();
  try {
    if (window.speechSynthesis) window.speechSynthesis.onvoiceschanged = function () {};
  } catch (e) {}

  /* ── 两个角色的脸（内联 SVG，全站唯一一份）─────────────────────
     放在这里而不是 initChat 里：小精灵页、桌宠小圆、画中画都要用，
     而它们不调 initChat。上一版画在 initChat 内部，结果小精灵页的头像
     是一个空框 —— 拿不到就静默失败，比画得难看更难发现。

     2026-11-20 第四版（定稿）：**纸壳身体 + 一块长方形黑屏当脸**。
     前三版都在「画一张脸」里打转：黄圆脸像表情包、方脸配老花镜缩到 34px 变两团白、
     米黄圆脸又跟小包撞。这一版不画脸了，画**一台机器**：

       · 外面是米黄纸壳（就是快递盒/老收音机那种压纸），带墨边和一条顶盖缝。
         它坐在桌角像件旧家电，不像吉祥物 —— 老人对旧家电没有戒心，不会觉得"这是个玩具"。
       · 脸是一块长方形黑屏，眼睛嘴巴全是白色，只画「微笑」一种表情。
         单色屏的好处是缩多小都认得出来：46px 头像、34px 画中画、25px 社区小签，
         永远是「一块黑 + 两个白点 + 一道白弧」。
       · 不做表情切换、不做眨眼。表情一多就变成社交软件，老人要的是一个稳的东西。

     小包那边不动：米黄圆团子，靠形状分（方壳的是办事的，圆团子的是陪着的）。 */
  var FACE_AI = '<svg viewBox="3.2 3.6 41.6 41.6" aria-hidden="true" focusable="false">' +
    '<rect x="4.6" y="5.2" width="38.8" height="37.2" rx="8.5" fill="#f7dc9a" stroke="#1e1e1e" stroke-width="2.4"/>' +
    '<path d="M10.8 9.6h26.4" stroke="#cfb273" stroke-width="1.9" stroke-linecap="round"/>' +
    '<rect x="10.8" y="13.1" width="26.4" height="20.6" rx="2.8" fill="#1c1b17" stroke="#1e1e1e" stroke-width="1.2"/>' +
    '<circle cx="18" cy="21.8" r="2.8" fill="#fdfaf3"/>' +
    '<circle cx="30" cy="21.8" r="2.8" fill="#fdfaf3"/>' +
    '<path d="M19.8 26.7c1.35 2.15 2.8 3.2 4.2 3.2s2.85-1.05 4.2-3.2" fill="none" stroke="#fdfaf3" stroke-width="2.3" stroke-linecap="round"/>' +
    '</svg>';

  /* 头顶那颗小芽：原来是一根黑色弯钩，在缩略图里读成「天线」或者「尾巴」，
     而且和身上所有部件一样是墨线，看不出是活的东西。
     改成两片叶子——不用黑边，绿本身就是全画面唯一的绿，一眼认得出。
     两片叶的「根」都落在茎顶同一个点 (24, 7.6) 上，所以中间没有东西出头；
     叶子朝上斜出 50 度（不是平摊）。平摊的两片叶会读成兜风耳或八字胡，
     越接近竖直越像兔耳朵 —— 50 度是这两种误读的中间地带。
     叶尖不能再加尖角：椭圆的两端本来就是圆头。 */
  var FACE_ELF = '<svg viewBox="0 0 48 48" aria-hidden="true" focusable="false">' +
    '<path d="M24 11.2c0-0.9 0-1.9 0-3.6" fill="none" stroke="#3f7f52" stroke-width="2.2" stroke-linecap="round"/>' +
    '<circle cx="24" cy="7.6" r="1.35" fill="#6ca96b"/>' +
    '<ellipse cx="21.81" cy="5" rx="3.4" ry="1.85" transform="rotate(50 21.81 5)" fill="#5fa169"/>' +
    '<ellipse cx="26.19" cy="5" rx="3.4" ry="1.85" transform="rotate(-50 26.19 5)" fill="#79b573"/>' +
    '<circle cx="13.4" cy="10.4" r="4.8" fill="#e9c169" stroke="#1e1e1e" stroke-width="2.2"/>' +
    '<circle cx="34.6" cy="10.4" r="4.8" fill="#e9c169" stroke="#1e1e1e" stroke-width="2.2"/>' +
    '<rect x="6.2" y="9.6" width="35.6" height="32.4" rx="14" fill="#f2d68b" stroke="#1e1e1e" stroke-width="2.4"/>' +
    '<ellipse cx="24" cy="35.4" rx="8.6" ry="5.2" fill="#fdfaf3" opacity=".95"/>' +
    '<circle cx="17.6" cy="20.6" r="3.1" fill="#1e1e1e"/>' +
    '<circle cx="30.4" cy="20.6" r="3.1" fill="#1e1e1e"/>' +
    '<circle cx="16.5" cy="19.4" r="1.1" fill="#fdfaf3"/>' +
    '<circle cx="29.3" cy="19.4" r="1.1" fill="#fdfaf3"/>' +
    '<path d="M20.6 26.6c1.2 1.9 2.2 2.7 3.4 2.7s2.2-.8 3.4-2.7" fill="none" stroke="#1e1e1e" stroke-width="2.1" stroke-linecap="round"/>' +
    '<circle cx="12.4" cy="26.4" r="2.2" fill="#e8836a" opacity=".85"/>' +
    '<circle cx="35.6" cy="26.4" r="2.2" fill="#e8836a" opacity=".85"/>' +
    '</svg>';

  window.YL.FACE_AI = FACE_AI;
  window.YL.FACE_ELF = FACE_ELF;

  /* ── 5. 对话页接线（只有 chat.html 有 #msgs 时执行）──────── */
  window.YL.initChat = function () {
    var msgs = document.getElementById("msgs");
    if (!msgs) return;

    var ctx = { fraudTouched: false, askedDizzy: false, raw: {} };
    // 播报开关的初始值跟设置走，不能每次都默认开
    var speechOn = (LS.get("ylzs_speak") || "on") === "on";
    var lastMe = "";            // 老人最近一句原话，跟通知一起留给家里人
    var inputApi = null;                       // 输入行句柄，push 里要用
    var LOG_KEY = "ylzs_log", LOG_MAX = 200;

    /* 对话背景：设置页写 ylzs_bg（内置六选一）或 ylzs_bg_img（自己传的图）。
       自传图优先，因为用户传了就是想看见它。
       size/position 走 CSS（.msgs 上写着 cover），这里只管换图。 */
    function applyBg() {
      var img = LS.get("ylzs_bg_img");
      if (img) {
        msgs.style.backgroundImage = 'url("' + img + '")';
        msgs.style.backgroundSize = "cover";
        msgs.style.backgroundPosition = "center";
        return;
      }
      msgs.style.backgroundImage = "";
      var id = String(LS.get("ylzs_bg") || "p1").replace(/^p/, "");
      if (/^[1-6]$/.test(id)) msgs.classList.add("bgp-" + id);
    }
    applyBg();

    /* 底部那行提示要跟着真实能力走（2026-12-07）。
       https 下话筒真能用（getUserMedia → /api/v2/asr，华为云一句话识别），
       就指话筒；http 下 navigator.mediaDevices 是 undefined，按下去只会弹
       「这个网址浏览器不给麦克风」，这时候指输入法自带的小话筒才是真话。
       宁可话少一点，也不能指一个按了没反应的键 —— 那是假招牌。 */
    (function () {
      var h = document.getElementById("imehint");
      if (!h) return;
      if (!(navigator.mediaDevices && navigator.mediaDevices.getUserMedia)) {
        h.textContent = "打不动字，用键盘上的小话筒说";
      }
    })();

    /* 「换了背景，要切两次页面、等 4 秒才看得见」的真因：
       从设置页按返回时，浏览器恢复的是缓存里的整页快照（bfcache），
       DOM 还是旧的，脚本一行都不重跑。监听 pageshow 重涂一次就好。
       顺带解决另一种情况——后台切回前台时页面被判为过期。 */
    window.addEventListener("pageshow", function (e) { if (e.persisted) applyBg(); });

    /* 时间：只在隔了 5 分钟以上才插一条分隔。
       每句话前面都挂时间，反而看不清哪句是新的。 */
    var lastTs = 0;
    function stampLabel(ts) {
      var d = new Date(ts), n = new Date();
      var hm = ("0" + d.getHours()).slice(-2) + ":" + ("0" + d.getMinutes()).slice(-2);
      if (d.toDateString() === n.toDateString()) return "今天 " + hm;
      var y = new Date(n.getTime() - 86400000);
      if (d.toDateString() === y.toDateString()) return "昨天 " + hm;
      return (d.getMonth() + 1) + "月" + d.getDate() + "日 " + hm;
    }
    function stamp(ts) {
      if (lastTs && ts - lastTs < 5 * 60 * 1000) return;
      lastTs = ts;
      msgs.appendChild(el("div", "timediv", stampLabel(ts)));
    }

    /* 历史落本地：设置页要按关键字搜聊天记录，不存就无从搜起。
       只留最近 200 条 —— 老手机的存储不是无限的。 */
    function logPush(who, text, ts, src) {
      try {
        var arr = JSON.parse(LS.get(LOG_KEY) || "[]");
        if (Object.prototype.toString.call(arr) !== "[object Array]") arr = [];
        var one = { t: ts, w: who, x: text };
        // 依据跟着历史一起存：不存的话，刷新一下「看官网」就没了，
        // 老人回头想核那一句，只能从头再问一遍。
        if (src && src.org) one.s = src;
        arr.push(one);
        if (arr.length > LOG_MAX) arr = arr.slice(arr.length - LOG_MAX);
        LS.set(LOG_KEY, JSON.stringify(arr));
      } catch (e) {}
    }

    /* 两个角色的脸，内联 SVG 画，不依赖图片文件（离线、弱网、404 都不用管）。

       2026-11-21 定稿：小智不画脸了，改画**一台机器**。
         · 小智 = 米黄纸壳 + 一块长方形黑屏当脸，白色眼睛嘴巴，只有微笑。
           它不是吉祥物，是「摆在桌上的一件旧家电」——计算器、收音机、电子表那种。
           老人对旧家电没有戒心，也不会觉得"这是个玩具"。
           单色屏的好处：缩到 26px 还是「一块黑 + 两个白点 + 一道白弧」，永远认得出来。
         · 小包 = 米黄圆团子（圆耳 + 白肚皮 + 呆毛 + 腮红），还是走可爱。
           它负责的是「陪着您」这件事，圆和软是对的。

       两者靠形状分人，不靠颜色分：方壳的是办事的，圆团子的是陪着的。
       都只用一个墨色描边 + 平涂，没有渐变、没有投影。 */
    /* 两个角色的脸在文件上面统一画好（YL.FACE_AI / YL.FACE_ELF），这里只取用。
       不能在 initChat 里定义 —— 小精灵页根本不调 initChat，那样它拿不到脸，
       头像会是一个空框（2026-11-20 实测踩过一次）。 */
    var FACE_AI = window.YL.FACE_AI;
    var FACE_ELF = window.YL.FACE_ELF;

    /* 喇叭图标用内联 SVG。原来写的是 🔊 表情，手机上没有表情字体时
       它会变成一个空方块 —— 看着错位，点了也看不出变化。 */
    var ICON_SAY_ON = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<path d="M4 9.4h3.3L12.2 5.2v13.6L7.3 14.6H4z" fill="currentColor"/>' +
      '<path d="M15.1 8.7a4.7 4.7 0 0 1 0 6.6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '<path d="M17.7 6a8.4 8.4 0 0 1 0 12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '</svg>';
    var ICON_SAY_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<path d="M4 9.4h3.3L12.2 5.2v13.6L7.3 14.6H4z" fill="currentColor"/>' +
      '<path d="M16 9.5l4.4 5M20.4 9.5l-4.4 5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '</svg>';

    /* 一条消息 = 头像 + 气泡 + 喇叭，三种角色共用同一套顺序，
       自己的那条靠 CSS 的 row-reverse 镜像（喇叭落在气泡左边）。
       2026-11-20：喇叭从「头像和气泡之间」挪到「气泡外侧」。
       原来它夹在头像和气泡中间，老人第一眼先看见两个方块并排，
       气泡反而被挤到第三位 —— 读的顺序被打断了。
       喇叭是气泡的附件，就该贴着气泡，而且贴外侧，别挡在读的路上。 */
    function push(who, text, opt) {
      opt = opt || {};
      // 留一条给家里人时，得让他看见「当时老人说的是哪句」。
      // 不带上下文的通知等于只说「出事了」，家属没法判断要不要马上回去。
      if (who === "me") lastMe = String(text == null ? "" : text);
      var ts = opt.ts || Date.now();
      if (!opt.replay) stamp(ts);
      var m = el("div", who === "me" ? "msg me" : "msg");
      var av;
      if (who === "ai") {
        av = el("div", "avatar av-ai");
        av.innerHTML = FACE_AI;
        av.setAttribute("aria-label", "小智");
      } else if (who === "elf") {
        av = el("div", "avatar av-elf");
        av.innerHTML = FACE_ELF;
        av.setAttribute("aria-label", "小精灵");
      } else {
        av = el("div", "avatar", "我");
      }
      var b = el("div", "bubble");
      b.innerHTML = textBold(text);
      // 有依据就贴在气泡里头最后一块（不另起一行，免得和头像、喇叭的排布打架）
      var sb = srcBlock(opt.src);
      if (sb) b.appendChild(sb);
      var say = el("button", "say");
      say.type = "button";
      say.innerHTML = ICON_SAY_ON;
      say.setAttribute("aria-label", who === "me" ? "听听我刚才说的话" : "听这一句");
      m.appendChild(av);
      m.appendChild(b);
      m.appendChild(say);
      /* 记下这一条的时间。原来是给「按天看」抽屉定位用的，
         抽屉 2026-12-05 删了，但时间戳仍然留着 ——
         以后要按天找、要导出聊天记录，都只能靠它（顺序号和文字匹配都不可靠）。 */
      m.dataset.ts = String(ts);
      msgs.appendChild(m);
      say.addEventListener("click", function () { playOne(say, text); });
      if (!opt.replay) logPush(who, text, ts, opt.src);
      /* 回放历史时不要每条都滚一次：一次打开要重排 200 遍，
         老手机上就是「点进来先卡两秒」。回放完统一滚一次。 */
      if (!opt.replay) msgs.scrollTop = msgs.scrollHeight;
      return m;
    }

    /* 对外开一个口子（2026-11-22）：小精灵被拉进聊天 / 请回屋时，
       要在这个页面上用同一条气泡样式说一句 —— 不用另写一套 DOM，
       否则头像、喇叭、时间分隔全得复制一遍，早晚长歪。 */
    window.YL.chatPush = function (who, text) {
      var node = push(who, text, {});
      /* 插进去那一刻 scrollHeight 还没算完，而且 .msgs 上有 scroll-behavior: smooth，
         直接改 scrollTop 会走一段动画 —— 插话这种「系统推给你看」的消息，
         老人等这半秒动画只会觉得卡。这里临时关掉平滑滚动，滚到位再恢复。 */
      setTimeout(function () {
        var old = msgs.style.scrollBehavior;
        msgs.style.scrollBehavior = "auto";
        msgs.scrollTop = msgs.scrollHeight;
        msgs.style.scrollBehavior = old;
      }, 60);
      return node;
    };

    /* 气泡里的文字原样显示，只把数字加粗一点（「120」「135 / 86」这些），
       老人扫一眼就能抓住重点。先整体转义再包标签，模型吐出来的 < & 不会破坏结构。
       2026-11-24 加：**两星号之间** 渲染成加粗。常识库用这个标出最要紧那半句
       （「出不了声、脸发紫、抓脖子」「单位要在三十天内」）。
       做法是先把加粗段换成占位符，再跑数字加粗，最后还原 ——
       不这么做的话，数字正则会把 <span class="b"> 里的标签也一起吃掉。 */
    var _BOLD_AZ = "abcdefghijklmnopqrstuvwxyz";
    function textBold(s) {
      var t = String(s == null ? "" : s)
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;");
      var bold = [];
      t = t.replace(/\*\*([^*]{1,60})\*\*/g, function (_, x) {
        var i = bold.length;
        bold.push(x);
        return "\u0001" + _BOLD_AZ.charAt(i % 26) + "\u0002";
      });
      t = t.replace(/([^\s]*\d[^\s]*)/g, '<span class="num">$1</span>');
      t = t.replace(/\u0001([a-z])\u0002/g, function (_, c) {
        var i = _BOLD_AZ.indexOf(c);
        return bold[i] == null ? "" : '<span class="b">' + bold[i] + "</span>";
      });
      return t;
    }

    /* ── 依据块（2026-11-24）────────────────────────────────────
       用户原话：「ai 说的话必须让他们自己给出依据，给出回复依据对应的官网网址，
       严禁乱回复，严防幻觉。」

       所以常识库答的每一条，气泡底下都跟一块这个：一句「依据 · 哪家单位」，
       一颗能点开的官网按钮。老人不一定点，站在旁边的子女会点 ——
       这一行就是给他们核的。

       三条规矩：
       ① 只摆真能打开的官网。没有网址就不摆按钮，绝不摆一颗点了回首页的假按钮。
       ② 不写「点我查看详情」这种含糊话，写清是哪家单位。
       ③ 链接走 browse.html 的外链模式（它自带「用浏览器打开」那颗键），
          不直接 location.href 跳走 —— 跳出小智就回不来了。 */
    function srcBlock(src) {
      if (!src || !src.org) return null;
      var box = el("div", "srcbox");

      function row(org, why) {
        var r = el("div", "srcrow");
        r.appendChild(el("span", "srcb", "依据"));
        r.appendChild(el("span", "srco", org + (why ? "：《" + why + "》" : "")));
        box.appendChild(r);
        return r;
      }

      /* 第一依据给一颗能点的按钮，第二条（如果有）只写机构名。
         为什么第二条不给按钮：两颗一模一样的「看官网原文」并排，
         老人会站在那儿想「点哪个才对」—— 而这本来不该是他要做的选择。
         第一条永远是主要依据（疾控、人社部那几家），够他核了。 */
      row(src.org, src.why || "");
      if (src.url) {
        var a = el("a", "srcgo");
        a.textContent = "看官网原文";
        a.href = "browse.html?url=" + encodeURIComponent(src.url) +
                 "&name=" + encodeURIComponent(src.org) + "&official=1" +
                 (window.YL_V ? "&v=" + window.YL_V : "");
        box.appendChild(a);
      }
      if (src.org2) {
        var r2 = row(src.org2, "");
        r2.classList.add("also");
      }
      return box;
    }
    if (window.YL) window.YL.srcBlock = srcBlock;   // 自检脚本用
    if (window.YL) window.YL.textBold = textBold;   // 自检脚本用（验 ** 加粗是否安全）


    /* 点喇叭：播这一条。正在播同一条时再点就停。 */
    var playingBtn = null;
    function playOne(btn, text) {
      if (playingBtn === btn) { stopSpeak(); return; }
      if (playingBtn) playingBtn.classList.remove("playing");
      playingBtn = btn;
      if (btn) btn.classList.add("playing");
      SPEECH.say(text, {
        onstart: function () { if (inputApi) inputApi.setSpeaking(true); },
        onend: function () {
          if (btn) btn.classList.remove("playing");
          if (playingBtn === btn) playingBtn = null;
          if (inputApi) inputApi.setSpeaking(false);
        }
      });
    }
    function stopSpeak() {
      SPEECH.stop();
      if (playingBtn) playingBtn.classList.remove("playing");
      playingBtn = null;
      if (inputApi) inputApi.setSpeaking(false);
    }
    window.YL.speakStop = stopSpeak;

    /* 上次的聊天记录：进页面先摊开，老人往上滚就能看见全部。
       这是「往上滚动可看见全部历史消息」那条要求的具体实现。 */
    var hadHistory = false;
    (function replay() {
      var arr = [];
      try { arr = JSON.parse(LS.get(LOG_KEY) || "[]") || []; } catch (e) { arr = []; }
      if (!arr.length) return;
      hadHistory = true;
      lastTs = 0;
      arr.forEach(function (it) {
        if (!it || !it.x) return;
        push(it.w === "me" ? "me" : it.w === "elf" ? "elf" : "ai", it.x,
             { ts: it.t || Date.now(), replay: true, src: it.s });
      });
      msgs.scrollTop = msgs.scrollHeight;
    })();

    /* ── 往上翻看以前说的（2026-11-22 加，2026-12-05 砍到只剩一件）──
       用户原话：「说多了就看不到前面那些」「估计也没做滑动浏览吧」。
       滑动本来就有，问题是屏幕上**没有任何东西告诉老人「上面还有」**。
       当时补了三件：顶部说明条、按天看抽屉、回最下面。
       2026-12-05 用户要求把前两件删掉，改成「问了才答」。
       所以现在只剩第三件。 */
    (function historyNav() {
      var toBottom = document.getElementById("tobottom");
      /* 2026-12-05：这条常驻的「往上滑，以前说的都还在 / 按天看」删了。
         用户原话「这个删掉去，改为老人询问怎么看之前说的话，
         小智给出对应查询方式」。它常年占着对话区最上面一行，
         而「上面还有话」这件事，说一次就够，不该天天占地方。
         现在改由话答：老人问「怎么看之前说的话」，
         social.py 的 history_where 告他怎么翻。
         这里只剩「回最下面」——那是他真翻上去了才会用到的东西。 */

      /* 「回最下面」：翻上去超过 400 才出现 */
      if (toBottom) {
        /* 它不能压在输入行上。底部是「输入行 + 一行提示 + 三个 tab」，
           高度随字号从 150 到 260 都出现过，写死一个数一定错位 ——
           这里量真实高度再放。字号切换、旋转屏幕后会变，所以也重放一次。 */
        function place() {
          var d = document.querySelector(".dock");
          var t = document.querySelector(".tabbar");
          toBottom.style.bottom = ((d ? d.offsetHeight : 0) + (t ? t.offsetHeight : 0) + 14) + "px";
        }
        place();
        setTimeout(place, 400);
        window.addEventListener("resize", place);

        msgs.addEventListener("scroll", function () {
          var far = msgs.scrollHeight - msgs.scrollTop - msgs.clientHeight;
          toBottom.classList.toggle("on", far > 400);
        });
        toBottom.addEventListener("click", function () {
          try { msgs.scrollTo({ top: msgs.scrollHeight, behavior: "smooth" }); }
          catch (e) { msgs.scrollTop = msgs.scrollHeight; }
        });
      }
    })();

    /* ── 陪您办：**已删除**（2026-12-11 晚，用户第二次否掉）──────
       这里原来是一层页面内小窗：三格（交水电费／挂号／叫车）→ 固定四步。
       用户原话：「这些全不要，具体软件一换，如微信缴费换支付宝，直接全没用了。」
       三格是我们替老人编的分类，四步里写死了「微信里搜网上国网」——
       他要用支付宝，四步一句都用不上。

       现在整个办事流程在后端 `service.py` 里做，一问一答往前走：
       哪一件 → 要不要陪 → 用什么软件 → 按软件给步骤 → 看不懂时主动问开不开小窗。
       网页这边只做两件事：把后端的话显示出来、把后端要开的窗开出来
       （网页开不了系统小窗，只能开页面内浮层，话术里不许说成"手机上的小窗"）。
       所以这一段**不留任何残留**：留着就会在某个分支把旧三格弹出来，
       和新的对话流打架，老人点哪个都不知道。
    */

    /* ── 陪您办浮层（网页能开的那一种）─────────────────────────
       2026-12-11 晚按用户重述的流程改：三格选业务那一套全删了，
       改成一问一答往前走。这一层只在**老人答应开小窗**之后才出现
       （后端 pip="yes"），内容是「当前这一步」+「好了」一个键。

       为什么网页这边只能做到这一步：
       系统级小窗（浮在微信上面）只有鸿蒙原生端能开（PiP 画中画）。
       网页开不了那个东西，能开的是页面内浮层 —— 界面上同样叫「小窗」，
       但话术里绝不许说成「手机上的小窗」，说了就是假招牌。

       为什么不在这里放「上一步/下一步」两颗键：老人正照着屏幕点，
       多一颗键就多一处按错的地方。走一步、说一句、他喊「好了」就够。 */
    var svcWin = null, svcOn = false;

    function svcWinBuild() {
      if (svcWin) return svcWin;
      var w = el("div", "svcwin");
      w.id = "svcwin";
      w.setAttribute("role", "dialog");
      w.setAttribute("aria-label", "陪您办");
      w.hidden = true;
      w.innerHTML = '<div class="svchd"><span class="svct">陪您办 · 我在旁边</span>' +
        '<button type="button" class="svcx" aria-label="收起小窗">×</button></div>' +
        '<div class="svcbody">' +
        /* 2026-12-12 用户真机反馈「这个不是小窗啊」「退出就没有了」。
           这两句都对，而且必须让他**事先**知道，不能等他退出去发现没了才明白。
           网页里的这张卡就是网页的一部分，浏览器不给我们浮在别的应用上面的权限
           （那是鸿蒙原生端才有的画中画）。所以这里把边界写成一句人话摆在最上面：
           他知道"别退出"，就不会白等一个再也不会出现的提示。 */
        '<div class="svchint">我就在这一页里陪着。您别退出这儿，退了我就跟不过去了。</div>' +
        '<div class="svcstep"><span></span></div>' +
        '<div class="svcrow"><button type="button" class="svcbtn primary" data-a="next">好了</button>' +
        '<button type="button" class="svcbtn" data-a="close">收起</button></div></div>';
      w.querySelector(".svcx").addEventListener("click", svcWinClose);
      w.addEventListener("click", function (e) {
        var b = e.target.closest ? e.target.closest("button[data-a]") : null;
        if (!b) return;
        var a = b.getAttribute("data-a");
        if (a === "close") { svcWinClose(); return; }
        // 「好了」走同一条对话链路 —— 不在浮层里另判一步。
        // 另判一套就是把「第几步」存两份，两份早晚错开。
        handle("好了");
      });
      (document.querySelector(".phone") || document.body).appendChild(w);
      svcWin = w;
      return w;
    }

    function svcWinSet(text) {
      if (!svcWin) return;
      var s = svcWin.querySelector(".svcstep span");
      if (s) s.textContent = String(text || "").replace(/^第[一二三四五六七八九十]+步，共[一二三四五六七八九十]+步。/, "")
        .replace(/\n+/g, " ");
      svcWin.hidden = false;
      svcWin.classList.add("on");
      svcOn = true;
    }

    function openSvcWin(text) {
      svcWinBuild();
      svcWinSet(text);
    }

    function svcWinClose() {
      if (!svcWin) return;
      svcWin.hidden = true;
      svcWin.classList.remove("on");
      svcOn = false;
      if (window.YL && window.YL.speakStop) window.YL.speakStop();
    }

    /* 自检用：断言要能看见「窗开没开」，别只看它有没有打印东西。 */
    if (window.YL) window.YL.svcWin = { open: openSvcWin, close: svcWinClose,
      isOpen: function () { return svcOn; } };

    function chips(list) {
      var old = msgs.querySelectorAll(".chips");
      for (var i = 0; i < old.length; i++) old[i].remove();
      if (!list.length) return;
      var row = el("div", "chips");
      list.forEach(function (label) {
        var b = el("button", "chip", label);
        b.type = "button";
        b.addEventListener("click", function () {
          /* 号码类按钮：「打 120」「打 12356」这类，点了要把号码真递到系统拨号盘上。
             2026-11-23 之前这里只回一句「我这就打」，什么也没发生 —— 老人放下手机等救护车。
             网页没有自己拨号的权限，能做到的是「把号码填好、剩下那一下交给他按」，
             而这恰好也是我们该给的那一下：最后一步必须是他自己的手。 */
          var tel = String(label).match(/(?:打|拨|救)\s*(1\d{2,5})/);
          if (tel) {
            try { location.href = "tel:" + tel[1]; } catch (e) {}
          }
          row.remove();
          handle(label);
        });
        row.appendChild(b);
      });
      msgs.appendChild(row);
      msgs.scrollTop = msgs.scrollHeight;
      /* 换行后的第二排 chip 会落到输入框底下（2026-11-24 截图踩到）。
         插进去那一刻行高还没算完，等版面定了再滚一次。 */
      setTimeout(function () {
        var sb = msgs.style.scrollBehavior;
        msgs.style.scrollBehavior = "auto";
        msgs.scrollTop = msgs.scrollHeight;
        msgs.style.scrollBehavior = sb;
      }, 90);
    }

    /* 开场功能卡（2026-12-04 晚）：把「这软件能干什么」压成一屏能放全的几行。
       为什么不一条一条念（原来的做法）：最大字号档下四条气泡要两屏，
       对话区自动贴底一滚，第一条就被推出屏幕 —— 老人第一眼看不见「这是什么软件」，
       跟「本末倒置」是同一个毛病。一张卡五行，点哪行就让它细讲哪行。
       行里的 q 是真实问题，走同一个 handle()，所以回复由后端链路算，
       不是写死的文案 —— 卡片只负责「指路」，不负责「假装知道」。 */
    function featureCard(rows) {
      var card = el("div", "fcard");
      /* 2026-12-07 按用户要求改：原来写「点一条，我细讲」。
         「一条」指什么，屏幕上没有这个东西对应它 —— 老人得先猜"一条"是啥。
         改成一个箱子的名字「功能区域」，跟上面那句欢迎语里的词一字不差：
         上头说"点下面「功能区域」里的选项"，低头看见的就是这四个字。 */
      card.appendChild(el("div", "fhead", "功能区域"));
      /* 2026-12-12：五行装进一个能自己滚的身子里。
         用户原话「功能区域是不止三个？那需要给功能区域做出滑动功能，现在无法滑动」。
         原来是靠整页对话区滚 —— 屏幕一矮，五行只有中间那两行能完整看见。 */
      var body = el("div", "fbody");
      rows.forEach(function (r) {
        var b = el("button", "frow");
        b.type = "button";
        b.appendChild(el("span", "fi", r.i));
        b.appendChild(el("span", "fn", r.t));
        b.appendChild(el("span", "fd", r.d));
        b.addEventListener("click", function () {
          card.remove();
          handle(r.q);
        });
        body.appendChild(b);
      });
      card.appendChild(body);
      var hint = el("div", "fhint", "↓ 往下滑，还有");
      card.appendChild(hint);
      msgs.appendChild(card);

      /* 限高按对话区实际高度算，不写死：手机档、桌面网页版、大字号档
         三种情况的可用高度差一截，写死就会「手机上刚好、电脑上还是切」。
         0.62 这个系数是留出上面那句欢迎气泡和下面输入行的位置 ——
         不追求「一屏看见五行」，只保证「每一行都能被看见」。 */
      function recalc() {
        if (!document.body.contains(card)) return;
        var cap = Math.floor(msgs.clientHeight * 0.62);
        if (cap < 160) cap = 300;   /* 量不到高度（隐藏/首帧）就用样式表那条兜底值 */
        body.style.maxHeight = Math.max(150, cap) + "px";
        /* 量一次：装得下就把上限撤掉（不撤会平白多一条滚动条，看着像还有东西）。 */
        if (body.scrollHeight <= body.clientHeight + 2) {
          body.style.maxHeight = "none";
          card.classList.remove("cut");
        } else {
          card.classList.add("cut");
        }
      }
      recalc();
      /* 桌面网页版拖大拖小窗口、手机转屏，都会改可用高度。
         不重算就会出现「刚才装得下，现在装不下但滚不动」——
         那是这一轮要修的那个毛病，只是换了个触发条件。 */
      window.addEventListener("resize", recalc);
      function hintUpd() {
        var rest = body.scrollHeight - body.scrollTop - body.clientHeight;
        hint.textContent = rest > 4 ? "↓ 往下滑，还有" : "↑ 往上滑，回上面";
      }
      body.addEventListener("scroll", hintUpd);
      hintUpd();

      /* 播报五行标题（2026-12-04 晚）：不认字的老人靠听。
         念的和屏上那五个词一字不差，只是把「点＋」念成「加号」——
         「＋」这个符号念出来老人听不懂。不念每行的说明，五行连说明念要二十秒。 */
      if (speechOn) {
        var names = [];
        rows.forEach(function (r) { names.push(r.s || r.t); });
        /* 2026-12-07：卡片标题改成「功能区域」之后，「点一条我细讲」这个说法
           在屏幕上不存在了，念出来就成了"照着念一句看不见的话"。
           改成「想听哪个，点哪个」—— 说的是一件他手能做的事。 */
        SPEECH.say(names.join("、") + "。想听哪个，点哪个。");
      }
      /* 2026-12-12 再改一次：
         ① 原来是「一路滚到底」，滚到底看到的是卡片尾部，头上几行被顶出去了 ——
            用户截图里正是「上面半句、下面切一半」。
            改成**把卡片头顶到可见区上沿**：先在屏幕上的永远是标题和头几行，
            这叫「从这头开始读」，剩下的靠卡片自己滚。
         ② 这张卡插入得晚（560ms），那一刻 emoji 字体、字号档都还在变高，
            scrollHeight 每变一次，滚到的位置就差半行 → 所以滚四次。 */
      function jumpTop(n) {
        var sb = msgs.style.scrollBehavior;
        msgs.style.scrollBehavior = "auto";
        /* 用两个矩形相减，不用 offsetTop：卡片的 offsetParent 是 .phone，
           对话区不一定，两个 offsetTop 相减在别的页面层级下会算错行。
           矩形相减再加当前滚动量，就是「卡片顶在内容里的绝对位置」。
           再减 8px 让标题上沿不贴着线。 */
        var top = card.getBoundingClientRect().top
                - msgs.getBoundingClientRect().top + msgs.scrollTop - 8;
        msgs.scrollTop = Math.max(0, top);
        msgs.style.scrollBehavior = sb;
        if (n > 0) setTimeout(function () { jumpTop(n - 1); }, n === 3 ? 60 : 180);
      }
      jumpTop(3);
    }

    /* 安全提示（「不转账、不点链接、不告诉验证码」这类）。
       2026-11-22 从消息流里搬到了标题栏正下方的一条固定行：
       插在对话里的时候，老人说上两句话它就滚上去了，再也翻不回来 ——
       而这类话恰恰是「必须被看见」的。现在它不再随对话滚走。
       没有 #nbar 的页面（理论上不该有）退回原来的做法，不至于丢内容。 */
    function notice(text) {
      var bar = document.getElementById("nbar");
      var tx = document.getElementById("nbartx");
      if (bar && tx) {
        tx.textContent = String(text || "");
        bar.hidden = !text;
        return;
      }
      var old = msgs.querySelector(".notice");
      if (old) old.remove();
      if (!text) return;
      var n = el("div", "notice", text);
      msgs.appendChild(n);
      msgs.scrollTop = msgs.scrollHeight;
    }

    /* 打开网页：给一张卡，不是一句回执。
       卡片上必须写清三件事 —— 哪一家、哪个域名、点了会怎样。
       老人自己不核对域名，但站在旁边的儿女会看；这一行就是给他们看的。
       链接只来自后端的白名单（algo/official_sites.py），前端不补、不改。 */
    function linkCard(p) {
      var raw = String(p.url || "");
      if (!raw) return;
      var host = raw;
      try {
        host = raw.charAt(0) === "/" ? "小智这儿" : (new URL(raw, location.href).host || raw);
      } catch (e) { host = raw; }
      var card = el("div", "linkcard");
      card.setAttribute("role", "button");
      card.setAttribute("tabindex", "0");
      var h = el("div", "lc-h");
      h.appendChild(el("span", "lc-b", p.official ? "官网" : "入口"));
      h.appendChild(el("span", "lc-t", p.title || "打开"));
      card.appendChild(h);
      card.appendChild(el("div", "lc-u", host));
      card.appendChild(el("div", "lc-go", "点这里打开"));
      function go() {
        var u = "browse.html?url=" + encodeURIComponent(raw) +
                "&name=" + encodeURIComponent(p.title || "") +
                "&official=" + (p.official ? "1" : "0");
        if (p.source) u += "&source=" + encodeURIComponent(p.source);
        if (p.note) u += "&note=" + encodeURIComponent(p.note);
        if (window.YL_V) u += "&v=" + window.YL_V;
        location.href = u;
      }
      card.addEventListener("click", go);
      card.addEventListener("keydown", function (e) {
        if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); }
      });
      msgs.appendChild(card);
    }

    /* 动作回执：家里打电话、打 120 这类副作用，老人必须看见「已经做了」。
       真实后端在 actions[] 里回传，这里翻译成人话，不显示工具名。 */
    /* 动作回执（2026-11-24 重写）。
       原来这里写着「已给您家里人发了消息」「正在拨打 120」——
       而后端一个请求都没发，我们也没有拨号能力。这不是文案问题，是谎报。
       现在：notify_family 真的 POST 一条记录（家属打开 family.html 能看见），
       emergency_120 什么都不说 —— 号码就在下面，按不按是他的事。 */
    var ACT_LABEL = {
      notify_family: "给家里人的提醒，我记下了 —— 他们打开就能看见",
      emergency_120: "",
      call: "",
      reminder: "已经记到「记一下」里了"
    };
    function sayNotify(a) {
      var p = (a && a.params) || {};
      try {
        req("/api/v2/notify", {
          method: "POST",
          body: {
            kind: String(p.reason || "talk"),
            reason: String(p.reason || ""),
            snippet: lastMe.slice(0, 120),
            code: famCode()
          }
        });
      } catch (e) {}
    }
    function actionLine(list) {
      (list || []).forEach(function (a) {
        if (!a) return;
        /* 语速（2026-12-09）：老人说「说慢点」，后端递这个动作，
           这里当场把设置改掉 —— 不让他再去设置页翻三层。
           只改 localStorage 一个键：`say` 每次开口都重读它（`u.rate`），
           `sayRemote` 还把它换成 `&s=-200` 写进 URL，所以下一句就生效，
           也不会被音频缓存住。设置页也读同一个键，进去看到的就是「慢一点」。 */
        if (a.tool === "slow_down" || a.tool === "speed_up") {
          var sp2 = a.tool === "slow_down" ? "slow" : "fast";
          try { LS.set("ylzs_speed", sp2); } catch (e) {}
          msgs.appendChild(el("div", "sysline", sp2 === "slow"
            ? "语速已经调慢一档，想改回来就说「说快点」"
            : "语速已经调快一档，想改回来就说「说慢点」"));
          return;
        }
        if (a.tool === "notify_family") sayNotify(a);
        /* 站内页面（以 / 开头）单独走一条：不能塞进 browse.html 那个内置浏览器，
           它是给外网用的，塞本地页面进去会显示「打不开」。所以这里做一颗
           「点这里」的按钮，他自己按了才跳 —— 不替他跳，跳走的是他的聊天。 */
        /* 2026-12-11 晚：办事流程整体搬到后端 `service.py`（一问一答），
           这里不再有「带 win 的办事动作」——那条路连三格一起删了。
           网页能开的小窗只有页面内浮层（系统级画中画只有鸿蒙端能开），
           由后端 pip="yes" 触发，见下面的 openSvcWin。 */
        if (a.tool === "open_url" && a.params && a.params.url &&
            String(a.params.url).charAt(0) === "/") {
          (function (p2) {
            var b = el("button", "btn", p2.title || "点这里");
            b.type = "button";
            b.style.cssText = "margin:8px 0 0;min-height:56px;padding:0 22px;align-self:flex-start";
            b.addEventListener("click", function () {
              location.href = p2.url + (window.YL_V ? "?v=" + window.YL_V : "");
            });
            msgs.appendChild(b);
          })(a.params);
          return;
        }
        // confirm://time 是内部确认，不是网页，不当链接处理
        if (a.tool === "open_url" && a.params && a.params.url &&
            String(a.params.url).indexOf("confirm://") !== 0) {
          linkCard(a.params);
          return;
        }
        var label = ACT_LABEL[a.tool];
        if (!label) return;
        msgs.appendChild(el("div", "sysline", label));
      });
      if (list && list.length) msgs.scrollTop = msgs.scrollHeight;
    }

    // 给自检脚本留一个入口：验证卡片结构，不参与正常流程
    if (window.YL) window.YL.linkCard = linkCard;

    /* 原来的「本地展开含糊话」已删除。
       它只在前端假装替后端讲话（「我不舒服」→ 四个选项），而后端根本不认这句话，
       于是线上那个红按钮点了等于没反应。正确的做法是在后端补一层：
       见 v2api/guard.py —— 老人说「我不舒服」时后端自己回追问 + 四个选项。 */

    async function handle(text) {
      push("me", text);

      // 维护演示用的上下文（真实情况由后端回传 next_context）
      if (has(text, M.fraud)) ctx.fraudTouched = true;
      if (ctx.fraudTouched && has(text, ["陌生人", "网上认识", "公检法", "孩子出事"])) ctx.fraudTouched = false;

      var r = await reply(text, ctx);
      if (r.raw) ctx.raw = r.raw;
      // 常识库答的带 src（依据 + 官网），普通回答没有 —— 有才画那一块
      var node = push("ai", r.text, { src: r.src });
      notice(r.notice || "");
      actionLine(r.actions);
      chips(r.chips || []);
      if (speechOn) playOne(node.querySelector(".say"), r.text);

      /* 小窗（2026-12-11）：只有老人自己答应了（后端 pip=yes）才开。
         ask 那一轮只是在问「要不要开」，老人还没点头 —— 替他开就是替他做主，
         而且他正要点屏幕上那片地方，突然冒出来一层会挡着。 */
      if (r.pip === "yes") openSvcWin(r.text);
      else if (svcOn && r.pip !== "ask") svcWinSet(r.text);

      /* 小包补一句（2026-11-24）。四个条件同时成立才说：
           ① 后端算出了这一轮该它说（elf_say）；
           ② 老人真的领养了它（没领养就在对话里冒出个小包，是撞鬼）；
           ③ 它已经被拉进这间屋（inChat）；
           ④ 今天没被老人请回去。
         延迟 900 毫秒 —— 小智那句还没念完它就插嘴，老人听不清谁在说。
         小包这句**不自动播报**：两个声音抢一个喇叭，只会互相截断。
         气泡右边有喇叭，想听点一下。 */
      if (r.elfSay && window.YL && YL.elf && YL.elf.adopted && YL.elf.adopted()) {
        var st = YL.elf.read();
        if (st.inChat) {
          setTimeout(function () {
            if (YL.chatPush) YL.chatPush("elf", r.elfSay);
          }, 900);
        }
      }
    }

    /* 播报开关（顶栏最右）。
       2026-11-19 重做：原来是单个 🔊 表情按钮，手机上表情字体缺失时会变成
       空方块，看着错位、点了也看不出变化。现在图标 + 文字「开 / 关」双保险，
       图标是内联 SVG，不依赖表情字体；开的时候有浅蓝底。
       打开时当场念一句——不念一句，老人没法确认它到底开没开。 */
    var SPK_ON = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<path d="M4 9.4h3.3L12.2 5.2v13.6L7.3 14.6H4z" fill="currentColor"/>' +
      '<path d="M15.1 8.7a4.7 4.7 0 0 1 0 6.6" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '<path d="M17.7 6a8.4 8.4 0 0 1 0 12" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '</svg>';
    var SPK_OFF = '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false">' +
      '<path d="M4 9.4h3.3L12.2 5.2v13.6L7.3 14.6H4z" fill="currentColor"/>' +
      '<path d="M16 9.5l4.4 5M20.4 9.5l-4.4 5" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round"/>' +
      '</svg>';
    var spk = document.getElementById("speak");
    function paintSpk() {
      if (!spk) return;
      spk.setAttribute("aria-pressed", String(speechOn));
      spk.setAttribute("aria-label", speechOn ? "语音播报：开，点一下关掉" : "语音播报：关，点一下打开");
      spk.innerHTML = (speechOn ? SPK_ON : SPK_OFF) +
        '<span class="spklb">' + (speechOn ? "开" : "关") + "</span>";
    }
    if (spk) {
      paintSpk();
      spk.addEventListener("click", function () {
        speechOn = !speechOn;
        LS.set("ylzs_speak", speechOn ? "on" : "off");
        paintSpk();
        if (!speechOn) { stopSpeak(); toast(phoneEl(), "不念了，要听再点一下"); return; }
        SPEECH.say("好，我念给您听。", {});
        toast(phoneEl(), "打开了，以后我说话都念出来");
      });
    }

    /* 功能面板（点＋切出来）：相册 / 拍照 / 打电话 / 文件 / 位置，
       下面一行是办事、记一下、小精灵。
       「有人骗我」撤了：真被骗的人分辨不出自己被骗，让他在最慌的时刻
       先做一次判断题，等于把责任推回给老人。改成小精灵按天推一条。 */
    var fmenu = document.getElementById("fmenu");
    function openMenu(open) {
      if (!fmenu) return;
      fmenu.classList.toggle("on", !!open);
      if (open) {
        try { if (document.activeElement) document.activeElement.blur(); } catch (e) {}
        msgs.scrollTop = msgs.scrollHeight;
      }
    }

    /* 改一条气泡里的字（2026-11-24 加，给「图我收到了，我看看…」用的）。
       老人发完图到看见回答中间有一两秒，这段时间屏幕上必须有东西在动，
       否则他会以为没发出去、再发一遍。 */
    function setBubble(node, text) {
      if (!node) return;
      var bb = node.querySelector(".bubble");
      if (bb) bb.innerHTML = textBold(text);
      msgs.scrollTop = msgs.scrollHeight;
    }

    /* 把图压小再上传（2026-11-24，2026-11-25 加固）。
       手机相册原图 3～5MB，走 4G 上传要十几秒，老人等到第五秒就以为卡死了。
       压到宽 ≤1400 / jpeg 0.72 后一般 80–200KB，识别率几乎不变 ——
       华为云 OCR 那边也会先缩再识别，压太狠才影响字。

       2026-11-25 加固三处（都是「发了图没反应」的真实成因）：
       ① 长截图封顶。老人会滚屏截一整段聊天记录，1080×8000 这种高达 860 万像素。
          iOS 的 canvas 面积上限约 1670 万，超了**不报错**，toDataURL 直接返回
          "data:,"，于是我们拿到一个「不是空串但没内容」的地址发上去，
          后端剥完前缀剩个空字符串 —— 老人看到的是「图我认不出来」。
          现在按总像素封顶，宁可缩得狠一点，也不让它静默变空白。
       ② "data:," 当失败处理。判空只写 `!data` 抓不到它。
       ③ 透明 PNG 先铺白底。安卓有些机型截图带 alpha，直接转 jpeg 会变黑底，
          黑底黑字 OCR 一个字都认不出。 */
    function shrink(file, cb) {
      var url = URL.createObjectURL(file);
      var img = new Image();
      var done = false;
      function finish(v) {
        if (done) return;
        done = true;
        try { URL.revokeObjectURL(url); } catch (e) {}
        cb(v);
      }
      img.onload = function () {
        var w0 = img.naturalWidth || img.width || 0;
        var h0 = img.naturalHeight || img.height || 0;
        if (!w0 || !h0) { finish(""); return; }
        var MAXW = 1400, MAXH = 4200, MAXPX = 5200000;
        var s = Math.min(1, MAXW / w0, MAXH / h0, Math.sqrt(MAXPX / (w0 * h0)));
        var w = Math.max(1, Math.round(w0 * s));
        var h = Math.max(1, Math.round(h0 * s));
        var cv = document.createElement("canvas");
        cv.width = w; cv.height = h;
        var data = "";
        try {
          var ctx = cv.getContext("2d");
          ctx.fillStyle = "#ffffff";
          ctx.fillRect(0, 0, w, h);
          ctx.drawImage(img, 0, 0, w, h);
          data = cv.toDataURL("image/jpeg", 0.72);
        } catch (e) { data = ""; }
        if (!data || data === "data:," || data.length < 200) { finish(""); return; }
        finish(data);
      };
      // iPhone 的 HEIC 在这个浏览器里解不开 —— 不是图坏了，是格式不认识。
      img.onerror = function () { finish(""); };
      img.src = url;
    }

    /* 认字（2026-11-24，2026-11-25 补「把认出来的字给人看」）。
       成功后把认出来的字原样送进对话，由后端既有的守卫/常识库/育儿层去答 ——
       这里不做任何「看图猜测」。认不出就说认不出，让老人补一句；绝不编图里有什么。

       为什么要把字显示出来：老人发截图，心里是有个「我发的是啥」的预期的。
       只回一句「读了 12 个字」，他没法判断我们读对没有，也不知道接下来该说什么。
       把前两行摆出来，他一眼能对上：对了他就接着问，错了他会说「不是这个」。 */
    async function readText(tip, dataUrl) {
      var r = null, d = null;
      try {
        r = await fetch(API + "/api/v2/ocr", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ image: dataUrl })
        });
        try { d = await r.json(); } catch (e2) { d = null; }
      } catch (err) {
        setBubble(tip, "网断了，图没发出去。您再发一次，或者嘴上说一句。");
        return;
      }
      if (!r || !r.ok || !d || !d.ok) {
        var why = (d && (d.detail || d.message)) || "";
        var code = r ? r.status : 0;
        if (code === 501) {
          setBubble(tip, "这个版本还认不了字。\n我只会认图里的字，看不懂画面。您嘴上说一句，我照样能答。");
        } else if (code === 422) {
          setBubble(tip, "这张图上我没认出字。\n我只会认图里的字，看不懂画面 —— 您说一句这是什么，比如「这是我的化验单」。");
        } else if (code === 413) {
          setBubble(tip, "这张图太大了，换一张再发。");
        } else {
          /* 原因只进控制台，不进气泡（2026-11-25）。
             把「APIG.0602 bad request」摆给七十岁的人看，他只会以为手机坏了；
             真正做的人要看，就翻 /api/v2/health 的 ocr.last_why，那儿写得更全。 */
          if (why) { try { console.warn("[ocr]", code, why); } catch (e3) {} }
          setBubble(tip, "图我认不出来。\n我只会认图里的字，看不懂画面。您嘴上说一句，我照样能答。");
        }
        return;
      }
      var text = String(d.text || "").trim();
      /* 2026-12-01：后端就算回 200 也可能一个字都没认出来（比如一张纯图片）。
         原来这里不管有没有字都拼「图上的字我认出来了：」+ 空 +
         「认错了您直接说」—— 用户手机上看到就是一个标题加一片空白，
         比什么都不说还让人糊涂。现在没字就直说没字。 */
      if (!text) {
        setBubble(tip, "这张图上我没找到字。\n我只会认图里的字，看不懂画面 —— 您说一句这是什么，比如「这是我的化验单」，我照样能答。");
        return;
      }
      var lines = text.split("\n").filter(function (s) { return s.trim(); });
      var head = lines.slice(0, 2).join(" / ");
      if (head.length > 46) head = head.slice(0, 46) + "…";
      /* 2026-12-01 用户要求：必须让老人知道「只认字、不认画」。
         为什么写在成功这一句里而不是弹一次说明：他不看说明，只看回答。
         为什么用括号而不是单开一段：单开会把正经的答案挤下去，
         而老人真正要的是那几行字。 */
      setBubble(tip, "图里的字我认出来了（我只会认字，看不懂画面）：\n" + head
                   + "\n认错了您直接说，我按您说的答。");
      handle(text);
    }

    /* 发图片（2026-11-24 重做）。
       原来的版本只回一句「照片我收着了」—— 老人发截图就是要你看，
       一张写着「您的银行卡被冻结，请拨打…」的截图和一张风景照
       得到同一句回答，等于这个产品在他最需要的时候闭上了眼。 */
    function addPhoto(file) {
      if (!file) return;
      var url = URL.createObjectURL(file);
      var m = el("div", "msg me");
      m.appendChild(el("div", "avatar", "我"));
      var b = el("div", "bubble photo");
      var img = new Image();
      img.src = url;
      img.alt = "我发的图片";
      img.addEventListener("load", function () {
        msgs.scrollTop = msgs.scrollHeight;
        // 用完释放，连发几张图时老手机的 blob 会一直占着内存
        setTimeout(function () { URL.revokeObjectURL(url); }, 60000);
      });
      b.appendChild(img);
      var say = el("button", "say");
      say.type = "button";
      say.innerHTML = ICON_SAY_ON;
      say.setAttribute("aria-label", "听听我刚才说的话");
      // 和文字消息同一套顺序：头像 → 喇叭 → 气泡（row-reverse 会镜像过来）
      m.appendChild(say);
      m.appendChild(b);
      msgs.appendChild(m);
      msgs.scrollTop = msgs.scrollHeight;
      logPush("me", "[图片]", Date.now());

      /* 「看看上面写的什么」改成「认认上面写的字」：这不是措辞讲究。
         老人听到「看看」会以为我们真能看懂画面，接着发一张孙子照片，
         结果得到「这张图上我没找到字」，落差就出在这一句的承诺上。 */
      var tip = push("ai", "图我收到了，我认认上面写的字…");
      shrink(file, function (data) {
        if (!data) {
          // 解不开的图只有一种常见情况：iPhone 原相机拍的 HEIC。
          // 这不是「图坏了」，是浏览器不认识这个格式 —— 说清楚让他换个动作，
          // 别写「换一张试试」，他换十张也一样，只会以为是自己手机出毛病了。
          setBubble(tip, "这张图手机打不开，多半是 iPhone 相机的 HEIC 格式。\n"
                       + "您用「截图」发一张（按住电源键+音量上键），我就能认上面的字了。");
          return;
        }
        readText(tip, data);
      });
    }

    /* 传文件（2026-11-24 改）：PDF 也能认字，其余说实话看不了。
       老人手里真正的 PDF 只有一种 —— 医院公众号下载的化验单/检查报告。
       这种正是最该看懂的：把「肌酐 156」念给他听，比让他自己找箭头有用。 */
    function addFile(file) {
      if (!file) return;
      var name = file.name || "文件";
      // 从「文件」那一格选到图片也要认字（2026-11-25）。
      // 老人分不清「相册」和「文件」，很多人手机里的「文件」管理就摆在桌面第一屏，
      // 从那儿点进 DCIM 选一张图是常事。这里直接转给发图那条路，不再多问一句。
      if (/^image\//.test(file.type || "") || /\.(jpe?g|png|webp|bmp|gif|heic|heif)$/i.test(name)) {
        addPhoto(file);
        return;
      }
      push("me", "【文件】" + name);
      var isPdf = /\.pdf$/i.test(name) || file.type === "application/pdf";
      if (!isPdf) {
        push("ai", "这种文件我看不了。\n您把它拍张照、或者截个图发给我，我就能看了。");
        return;
      }
      if (file.size > 5 * 1024 * 1024) {
        push("ai", "这个文件太大了，我读不动。\n您截一页发我就行。");
        return;
      }
      var tip = push("ai", "文件我收到了，我看看里面写的什么…");
      var fr = new FileReader();
      fr.onload = function () { readText(tip, String(fr.result || "")); };
      fr.onerror = function () { setBubble(tip, "这个文件打不开，换一个试试。"); };
      fr.readAsDataURL(file);
    }

    /* 「发位置」删了（2026-11-24 用户实测：没有实际作用）。
       网页在 http 下根本拿不到定位（navigator.geolocation 会直接失败），
       点了只会弹一句「要 https」，老人以为是自己手机坏了。
       他要说在哪儿，一句「我在菜市场」比经纬度准得多，也听得懂。 */

    var pickAlbum = document.getElementById("pickalbum");
    var pickCamera = document.getElementById("pickcamera");
    var pickFile = document.getElementById("pickfile");

    function wirePicker(node, handler) {
      if (!node) return;
      node.addEventListener("change", function () {
        if (node.files && node.files[0]) handler(node.files[0]);
        node.value = "";   // 同一张图连选两次也要能触发 change
      });
    }
    wirePicker(pickAlbum, addPhoto);
    wirePicker(pickCamera, addPhoto);
    wirePicker(pickFile, addFile);

    if (fmenu) {
      fmenu.addEventListener("click", function (e) {
        var b = e.target.closest("button[data-act]");
        if (!b) return;
        var act = b.dataset.act;
        if (inputApi) inputApi.closeMenu();
        if (act === "album" && pickAlbum) { pickAlbum.click(); return; }
        if (act === "camera" && pickCamera) { pickCamera.click(); return; }
        if (act === "file" && pickFile) { pickFile.click(); return; }
        /* 「发位置」「打给家里人」两个键在 2026-11-24 按用户实测删掉了。
           代码也一起删，不留分支 —— 留着就是给人一条能点、点了没用的路。
           2026-12-04 用户要求加回一个「打电话」，但它跟被删的那个不是一回事：
           被删的是替老人拨真人号码（我们没有这个能力）；
           这个是跟小智语音聊天 —— 进 phone.html 的通话态（?talk=1），
           字幕加语音播报，每句都念出来。 */
        if (act === "call") {
          location.href = "phone.html?talk=1" + (window.YL_V ? "&v=" + window.YL_V : "");
          return;
        }
        if (act === "elf") { location.href = "elf.html" + (window.YL_V ? "?v=" + window.YL_V : ""); return; }
        if (act === "memo") { location.href = "memo.html" + (window.YL_V ? "?v=" + window.YL_V : ""); return; }
        // 生活常识手册（2026-11-24）：偏方对照官方做法，每条带依据。
        // 从这儿进是因为老人问过一次之后，多半还想再看一眼 ——
        // 聊天里那条回答已经滚上去了，得有个不用重问就能翻到的地方。
        if (act === "help") { location.href = "help.html" + (window.YL_V ? "?v=" + window.YL_V : ""); return; }
        if (act === "pay") {
          /* 2026-12-11 晚（第二次改）：这整条路的中间层都删了。
             过程是：前端自己 push 假回复 → 后端 social 的 want_service 回三格小窗
             → 三格挑业务 → 固定四步。用户当场否掉：「这些全不要，
             具体软件一换，如微信缴费换支付宝，直接全没用了。」
             现在「陪您办」这颗键只做一件事：把「我要办事」当一句话发给后端，
             由 service.py 一问一答往前走（哪一件 → 要不要陪 → 用什么软件 → 步骤）。
             前端不替后端说一个字。 */
          handle("我要办事");
        }
      });
    }

    // 首次进入：输入行 + 面板
    inputApi = ChatInput(document.getElementById("composer"), {
      /* 占位文字要短。xxl 档下 30px 的长句子会把输入框撑满，后半截被切在框外。 */
      placeholder: "说一句",
      onSend: handle,
      onMenu: openMenu,
      onStopSpeak: stopSpeak
    });
    if (new URLSearchParams(location.search).get("menu")) openMenu(true);   // 调试：?menu=1 直接展开

    function phoneEl() { return document.querySelector(".phone") || document.body; }

    // 从社区「不对劲 → 这是骗人的」跳过来（post.html 带的 say=fraud）：
    // 直接进防骗三问，不念开场白。这是社区举报和防骗引擎之间唯一的接线。
    var say = new URLSearchParams(location.search).get("say");
    if (say === "fraud") {
      // 这句话必须能穿过 fraud 分支拿到追问选项，不能用选项按钮里的那句现成话
      setTimeout(function () { handle("帖子里有人让我转钱交押金"); }, 240);
      return;
    }

    /* 首条消息（2026-12-04 晚按用户第三次意见重写：先讲功能，再讲自己）。
       用户原话：「字大、不用打字」这句是**本末倒置** —— 老人第一眼要知道
       「这软件能替我干什么」，不是「字够不够大」。所以顺序改成：

         ① 报名字（一句带过，不超过一行）
         ② 社区：看街坊发的事，「大家都在说」就是周边热点
         ③ 办事：交电费、挂号、叫车 + 加号里能打电话、能把字念出来（图片识字）
         ④ 小精灵在哪 + 设置在哪（字号、声音）

       四条的位置描述**全部按真实界面核过**，不照用户口述写：
         · 社区：顶栏左边有、底部 tabbar 第一个也是，两个入口都说「底下」不会错
         · 加号：输入框右边那个，确实在底部
         · 小精灵：**不在底部 tabbar**，在「＋」面板右下角那一格 —— 必须说「＋里的」
         · 设置：**在顶栏中间「小智 ▾」，不是底部**。底部 tabbar 那个「小智」
           是回对话页本身，点它进不了设置。用户口述的「底部小智二字」会把人指错，
           这里写「最上头中间」。
         · 设置页里没有「语速」，只有音色/方言/字号/播报 —— 不写没有的东西。

       有历史就不重复 —— 每次进页面都念一遍，像失忆又像复读。

       一条一条说：前一条念完再出下一条。播报关着时按 900 毫秒走。
       每条都留 12 秒兜底 —— 有的机型念完不回调 onend，
       没有这个兜底，开场就卡死在第一句。

       形式最后还是改成「一条 + 一张卡」（12-04 晚第三次实测定案）：
       四条气泡在**最大字号档**下要两屏，对话区自动贴到底一滚，
       第一条「这是个什么软件」直接被推出屏幕，老人开眼先看见「小精灵」——
       跟「本末倒置」是同一个毛病，只是换了个地方犯。
       所以：一条气泡报名字，四块功能压成一张五格卡，一屏放得全。
       每格点一下走同一个 handle()，回复是真链路算出来的，不是写死的。 */
    if (!hadHistory) {
      var cm = String(LS.get("ylzs_callme") || "").trim();
      var call = (cm && cm !== "您") ? cm + "，" : "您好，";
      /* 2026-12-07 用户定稿：欢迎语要点名「银龄智声」，并把下一步指到下面的功能区域。
         原句「我是小智，这是「银龄智声」」只报了名字，没说"接下来干什么"——
         老人听完不知道看哪儿。用户写的「我将帮助您熟悉软件作用」太书面，
         "软件作用"这四个字老人不认，改成「我一样一样讲给您听」。
         另外用户原话写的是「银铃」，按品牌正名统一成「银龄」。 */
      var HELLO = call + "欢迎使用「银龄智声」。点下面「功能区域」里的选项，我一样一样讲给您听。";
      push("ai", HELLO);
      if (speechOn) SPEECH.say(HELLO);
      /* 卡片延迟一拍再出：push 里那次滚动时 scrollHeight 还没算完，
         卡片立刻插进去会滚不到位，最下面一格压在输入框底下。 */
      setTimeout(function () {
        /* 2026-12-10 用户真机实测后改的四处文案（原话：「指代不明确」）：
           ① 「街坊」→「社区」：老人不认这个词，他说的是「我们小区」「社区」。
           ② 「办事」不摆在功能格里当按键名 —— 办事是我们的服务，不是一个按钮；
              改叫「陪您办」，说明是陪着，不是替他办（红线：不代劳）。
           ③ 「点＋」→「输入框菜单」：原来这两个字只对我们自己有意义，
              老人照着念也找不到那个键；现在直说它在输入框右边。
           ④ 「小精灵」的位置说明跟着改：不再说「在＋里」，说「输入框菜单里」。 */
        featureCard([
          { i: "🏘", t: "社区", d: "邻居发的事和热点", q: "社区里都有啥" },
          { i: "📋", t: "陪您办", d: "交电费、挂号、叫车", q: "怎么交电费" },
          { i: "📞", t: "输入框菜单", d: "在输入框右边", q: "输入框菜单里有啥" },
          { i: "🌿", t: "小精灵", d: "在输入框菜单里", q: "小精灵在哪" },
          { i: "⚙️", t: "字号", d: "最上头「小智」", q: "字号在哪调" }
        ]);
      }, 560);
      return;
    }

    /* 小精灵按天推一条防骗常识：三天一条，进页面才推，不打断正在说的话。
       第一次用的人不推 —— 还没跟小智说过一句话，上来就教育人不对。

       内容从哪儿来（2026-11-23 改）：以前读的是本文件里写死的 YL.ANTI_TIPS，
       现在优先读 /api/v2/anti —— 那是后端每天从官方站抓的真内容，带原文网址。
       点「看原文」进 read.html，看到的是官网正文的大字版。
       接口不通就退回本地那八条，卡片上写明「本地整理」，不冒充官网。 */
    (function tipPush() {
      var bucket = Math.floor(Date.now() / 86400000 / 3);
      if (LS.get("ylzs_tip_day") === String(bucket)) return;

      function put(title, src, url) {
        LS.set("ylzs_tip_day", String(bucket));
        var card = el("div", "tipcard");
        card.appendChild(el("div", "tk", "小精灵 · 防骗"));
        card.appendChild(el("div", "tt", title));
        if (src) card.appendChild(el("div", "ts", src));
        var more = el("button", "btn", url ? "看原文" : "看怎么防");
        more.type = "button";
        more.addEventListener("click", function () {
          location.href = url
            ? "read.html?u=" + encodeURIComponent(url) + (window.YL_V ? "&v=" + window.YL_V : "")
            : "elf.html" + (window.YL_V ? "?v=" + window.YL_V : "") + "#anti";
        });
        card.appendChild(more);
        msgs.appendChild(card);
        /* 滚到底要滚两次，而且这两次都得「跳」过去，不能滑。
           .msgs 上开了 scroll-behavior: smooth —— 平滑滚动好看，但滚动动画
           要 0.3 秒，这 0.3 秒里卡片底部的「看原文」正好被输入框压着，
           截图截到的、老人第一眼看到的，都是一个按不到的按钮。
           第一次是插进去的当下（那时还没排版完，scrollHeight 量矮了），
           第二次等 150 毫秒版面定了再跳一次，直接贴到底。 */
        function jumpBottom() {
          var sb = msgs.style.scrollBehavior;
          msgs.style.scrollBehavior = "auto";
          msgs.scrollTop = msgs.scrollHeight;
          msgs.style.scrollBehavior = sb;
        }
        jumpBottom();
        setTimeout(jumpBottom, 150);
      }

      function fallback() {
        var tips = window.YL.ANTI_TIPS || [];
        if (!tips.length) return;
        put(tips[bucket % tips.length].short, "本地整理 · 取自 96110 公布的高发骗局", null);
      }

      if (window.YL && YL.req) {
        YL.req("/api/v2/anti").then(function (d) {
          if (d && !d.__err && d.ok && (d.items || []).length) {
            var t = d.items[0];
            put(t.title, t.src + " · 今日发布", t.url);
          } else {
            fallback();
          }
        });
        return;
      }
      fallback();
    })();
  };

  /* ── 图标：把页面里的表情符号就地换成粗线 SVG ──────────────
     页面源码里现在写的是 <span class="ic">🖼</span> 这种，要改 HTML
     得动 11 个文件、七八十处。这里按文字内容反查一张表就地替换，
     页面源码继续拿表情当占位符，替换只在这一处发生。
     认不出来的保持原样 —— 宁可留一个表情，也不要留一个空方块。 */
  var EMOJI_MAP = {
    "\uD83D\uDDBC": "album",
    "\uD83D\uDCF7": "camera",
    "\uD83D\uDCDE": "call",
    "\uD83D\uDCC4": "file",
    "\uD83D\uDCCD": "loc",
    "\uD83C\uDFEA": "pay",
    "\uD83D\uDCDD": "memo",
    "\uD83C\uDF3F": "elf",
    "\uD83C\uDFD8": "home",
    "\uD83D\uDCAC": "chat",
    "\uD83D\uDC64": "me",
    "\uD83C\uDFA4": "mic",
    "\uD83D\uDD0A": "speaker",
    "\uD83D\uDD08": "speaker",
    "\uD83D\uDD0D": "search",
    "\uD83D\uDCF1": "memo",
    "\uD83C\uDFE0": "home",
    "\uD83D\uDCB0": "pay",
    "\uD83D\uDCCC": "loc",
    "\u2699": "gear",
    "\uD83D\uDDA8": "print",
    "\uD83D\uDD12": "lock",
    "\uD83D\uDCA1": "bulb",
    "\uD83C\uDFE5": "hospital",
    "\uD83D\uDE95": "car",
    "\uD83D\uDC4D": "thumb",
    "\uD83D\uDD07": "speaker"
  };

  function iconize(root) {
    var nodes = (root || document).querySelectorAll(".ic, .k, .iconbtn");
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      if (n.getAttribute("data-ic")) continue;
      /* 变体选择符（U+FE0F）和零宽连接符会让「🖼️」和「🖼」不是同一个字符串，
         安卓和 iOS 打出来的还不一样，所以先归一化再查表。 */
      var t = (n.textContent || "").replace(/[\uFE0F\u200D\u20E3]/g, "").trim();
      var name = EMOJI_MAP[t];
      if (!name) continue;
      n.textContent = "";
      n.setAttribute("data-ic", name);
      n.className = (n.className ? n.className + " " : "") + "svgi";
      n.setAttribute("aria-hidden", "true");
    }
  }
  /* ── 我的帖子：本机记 id → 按 id 反查 → 审核通过说一声（2026-12-10）──
     没有登录体系（老人记不住密码，也不该为了看自己的帖子去填验证码），
     所以「我的」页靠这台手机记下的一串帖子 id 去后端反查。
     代价是换手机看不到 —— 这个代价我们认，比让老人填一次短信验证码小得多。

     为什么不按昵称查：昵称是他随口说的称呼（「张大妈」「老张」），
     重名的太多，按昵称查会把别人的帖子端到他面前。那不是小毛病，
     是把别人的东西给错了人。 */
  var MY_KEY = "ylzs_my_posts";
  var MY_OWN_KEY = "ylzs_my_owner";     // id → 发帖时后端给的凭据（2026-12-13）
  var SEEN_KEY = "ylzs_seen_review";

  function myPostIds() {
    try {
      var a = JSON.parse(LS.get(MY_KEY) || "[]");
      if (!Array.isArray(a)) return [];
      return a.filter(function (x) { return typeof x === "number" && x > 0; }).slice(0, 50);
    } catch (e) { return []; }
  }

  /* 发帖凭据：{帖子 id: 后端发的那串}（2026-12-13）。
     为什么另存一份而不是塞进 id 数组：数组里的东西只够「反查我的帖子」，
     证明不了「这条是我的」—— 用户抓到的 bug 就是这串 id 一旦混进别人的 id，
     别人的帖子底下就长出了「删掉这条」。凭据只有发帖人手里有，后端认它。 */
  function myPostOwners() {
    try {
      var o = JSON.parse(LS.get(MY_OWN_KEY) || "{}");
      return (o && typeof o === "object" && !Array.isArray(o)) ? o : {};
    } catch (e) { return {}; }
  }

  function myPostOwner(id) {
    var m = myPostOwners();
    return m[String(id)] || "";
  }

  function myPostAdd(id, owner) {
    var n = parseInt(id, 10);
    if (!n || n < 1) return;
    var a = myPostIds().filter(function (x) { return x !== n; });
    a.unshift(n);
    try { LS.set(MY_KEY, JSON.stringify(a.slice(0, 50))); } catch (e) {}
    /* 只记非空凭据。老接口/老页面没给的时候别写空串 ——
       写了空串会让「有没有凭据」这件事看起来像「有，但是空的」。 */
    if (typeof owner === "string" && owner) {
      var m = myPostOwners();
      m[String(n)] = owner;
      var keys = Object.keys(m);
      if (keys.length > 50) {
        // 只留最新 50 条：和 id 列表同一个上限，超了先扔最早记的那批
        keys.slice(0, keys.length - 50).forEach(function (k) { delete m[k]; });
      }
      try { LS.set(MY_OWN_KEY, JSON.stringify(m)); } catch (e) {}
    }
  }

  function seenMap() {
    try {
      var o = JSON.parse(LS.get(SEEN_KEY) || "{}");
      return (o && typeof o === "object") ? o : {};
    } catch (e) { return {}; }
  }

  /* 消息弹层。为什么不是 toast：一句「您的帖子成功通过审核」在屏幕上停 1.8 秒，
     老人还没抬头它就没了。要停住、要他按一下才走。 */
  function notice(text, okText) {
    var host = document.querySelector(".phone") || document.body;
    var old = host.querySelector(".sheet.ylnote");
    if (old && old.parentNode) old.parentNode.removeChild(old);
    var s = el("div", "sheet ylnote on");
    var box = el("div", "box");
    box.appendChild(el("h3", null, "有消息"));
    box.appendChild(el("p", null, text));
    var row = el("div", "row");
    var b = el("button", "btn", okText || "知道了");
    b.type = "button";
    row.appendChild(b);
    box.appendChild(row);
    s.appendChild(box);
    b.addEventListener("click", function () {
      if (s.parentNode) s.parentNode.removeChild(s);
    });
    host.appendChild(s);
    return s;
  }

  /* 查一次自己的帖子，有「上次是审核中、这次过了」的就说一声。
     社区页和「我的」页都调它：老人发完帖第一件事是回社区看，
     消息该在那儿碰见他，而不是非得再进一趟「我的」。 */
  async function reviewWatch() {
    var ids = myPostIds();
    if (!ids.length) return null;
    var d = await req("/api/v2/me/posts", { method: "POST", body: { ids: ids, owners: myPostOwners() } });
    if (!d || !Array.isArray(d.posts)) return null;   // 连不上就什么都不说，不猜
    var seen = seenMap();
    var fresh = [];
    d.posts.forEach(function (p) {
      var was = seen[String(p.id)];
      if (p.review_status === "ok" && was && was !== "ok" && !p.taken_down) fresh.push(p);
      seen[String(p.id)] = p.review_status || "";
    });
    try { LS.set(SEEN_KEY, JSON.stringify(seen)); } catch (e) {}
    if (fresh.length) {
      notice("您的帖子成功通过审核。社区里现在能看见了。");
    }
    return d.posts;
  }

  window.YL.myPostIds = myPostIds;
  window.YL.myPostOwners = myPostOwners;
  window.YL.myPostOwner = myPostOwner;
  window.YL.myPostAdd = myPostAdd;
  window.YL.notice = notice;
  window.YL.reviewWatch = reviewWatch;

  window.YL.iconize = iconize;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", function () { iconize(); });
  } else {
    iconize();
  }
})();
