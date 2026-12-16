/* 银龄智声 · 小精灵状态层（2026-11-22）

   小精灵（小包）和小智的分工是定死的：小智办事，小包陪着。
   所以这一层管的全是「陪着」需要的东西：领养了没有、一起多少天、
   今天打没打卡、攒了多少积分、设了哪些提醒、在不在一起说话。

   全部存在这台手机上（localStorage），一条都不上传 ——
   陪着的天数、攒的积分、提醒内容都是老人自己的事，没有理由离开他的手机。

   三条纪律（写在代码里，改之前先读）：
   ① 不编数字。没有的东西一律返回空，页面自己说「还没到」「查不到」。
      天气提醒我们没有接天气数据，就只能提醒「去看一眼天气」，不能报温度。
   ② 节日积分按固定公历算。春节、中秋、端午是农历，要一张逐年表，
      我没把握的年份不写 —— 宁可当年不翻倍，也不能给老人算错积分。
   ③ 打卡只记事实（哪天点了），不算「连续几天断了」，断了不惩罚、不提示。
*/
(function () {
  "use strict";

  window.YL = window.YL || {};
  var LS = window.YL_LS || (function () {
    return {
      get: function (k) { try { return localStorage.getItem(k); } catch (e) { return null; } },
      set: function (k, v) { try { localStorage.setItem(k, v); } catch (e) {} }
    };
  })();

  var KEY = "ylzs_elf_v1";

  var DEFAULTS = {
    adoptedAt: 0,          /* 领养时刻，毫秒。0 = 还没领养 */
    nickname: "小包",       /* 顶部标题，也用在气泡里的自称 */
    callMe: "您",          /* 它对老人的称呼：您 / 张阿姨 / 妈 …… */
    voice: "female",
    dialect: "auto",
    faceImg: "",           /* 自己传的头像（base64，已压到 200 宽） */
    room: "p1",            /* 房间/对话背景：内置六选一 */
    roomImg: "",           /* 自己传的背景（base64，已压到 900 宽） */
    inChat: true,          /* 是否拉进小智的聊天页 */
    chatOn: true,          /* 主动聊天开关 */
    chatFrom: 10,          /* 主动聊天时段，默认 10 点到 19 点 */
    chatTo: 19,
    /* 今天排的开口时刻（从零点起的分钟数）与已经说过的那几个。
       w 是排表时用的时段，老人改了时段就要重排 —— 见 planOf。
       存在这里不存内存：老人关掉页面再进来，不能把说过的话再说一遍。 */
    chatPlan: { d: "", w: [10, 19], at: [], sent: [] },
    chatUsed: { d: "", idx: [] },   /* 今天用过的句子序号，一天不重样 */
    /* 今天已经用「他以前说过的事」开过口没有（2026-12-05）。
       一天只许一次：这种句子最有分量，也最容易变成复读 ——
       天天问一遍「您说过糖尿病」，他会觉得这是个药盒，不是个伴。 */
    chatMemDay: "",
    points: 0,
    checks: {},            /* { "2026-11-22": 10 } 当天拿了多少分 */
    reminds: [],           /* 见 addReminder */
    weatherOn: true,       /* 每日天气提醒 */
    weatherAt: "19:00",
    weatherSpecial: true,  /* 突发天气（高温 / 恶劣天气）也提醒 */
    /* 到点要不要让小包主动来说一声（2026-11-22 加）。
       关掉它，提醒还记着、还能查，只是不再「来敲门」。
       「记着」和「来告诉您」是两件事，老人可能只要前者。 */
    notifyOn: true,
    lastHi: "",            /* 上次在小智聊天页打过招呼的日期，一天只打一次 */
    fired: {}              /* 已弹过的提醒：{ id+日期: 1 } */
  };

  /* 固定公历节日。days = 节日持续几天（首日翻倍发，其余每天 20）。
     春节 / 端午 / 中秋 / 重阳是农历，要逐年查表，这一版没收进来 ——
     算错积分的代价比少发一次大。 */
  var FEST = [
    { md: "01-01", name: "元旦", days: 3 },
    { md: "05-01", name: "劳动节", days: 5 },
    { md: "06-01", name: "儿童节", days: 1 },
    { md: "07-01", name: "党的生日", days: 1 },
    { md: "08-01", name: "建军节", days: 1 },
    { md: "09-10", name: "教师节", days: 1 },
    { md: "10-01", name: "国庆节", days: 7 }
  ];

  /* 提醒的七个分类。key 存库，name 给老人看，hint 是这一类默认怎么填。 */
  var TAGS = [
    { key: "med", name: "吃药", hint: "几点吃、吃几片" },
    { key: "visit", name: "复查", hint: "哪天、哪个医院" },
    { key: "birthday", name: "生日", hint: "谁的生日" },
    { key: "invite", name: "约好", hint: "跟谁、在哪儿" },
    { key: "buy", name: "买菜", hint: "买什么" },
    { key: "check", name: "查东西", hint: "出门前查一遍" },
    { key: "weather", name: "天气", hint: "用下面的开关" }
  ];

  function pad(n) { return (n < 10 ? "0" : "") + n; }

  /* 本地日期，不用 toISOString —— 那是 UTC，晚上 8 点后会算成第二天。 */
  function ymd(d) {
    d = d || new Date();
    return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate());
  }

  function read() {
    var raw = LS.get(KEY);
    var out = {};
    var k;
    for (k in DEFAULTS) {
      if (Object.prototype.hasOwnProperty.call(DEFAULTS, k)) out[k] = DEFAULTS[k];
    }
    if (!raw) return out;
    var o = null;
    try { o = JSON.parse(raw); } catch (e) { o = null; }
    if (!o || typeof o !== "object") return out;
    for (k in DEFAULTS) {
      if (!Object.prototype.hasOwnProperty.call(DEFAULTS, k)) continue;
      if (o[k] === undefined || o[k] === null) continue;
      // 类型对不上就丢掉旧值，免得一个坏字段把整页搞崩
      if (typeof DEFAULTS[k] === "object" && typeof o[k] !== "object") continue;
      out[k] = o[k];
    }
    if (!out.checks || typeof out.checks !== "object") out.checks = {};
    if (!out.reminds || Object.prototype.toString.call(out.reminds) !== "[object Array]") out.reminds = [];
    if (!out.fired || typeof out.fired !== "object") out.fired = {};
    return out;
  }

  function write(patch) {
    var o = read();
    if (patch) {
      for (var k in patch) {
        if (Object.prototype.hasOwnProperty.call(patch, k)) o[k] = patch[k];
      }
    }
    try { LS.set(KEY, JSON.stringify(o)); } catch (e) {
      // 相册里的大图会把配额撑爆。这里是静默失败最伤的地方，交给调用方提示。
      return { ok: false, data: o };
    }
    return { ok: true, data: o };
  }

  /* 节日当天能拿多少分。首日 = 月*10 + 日*1（国庆 10/1 → 101），
     节日其余天 = 20（原积分翻倍），平常 = 10。 */
  function gainOf(dstr) {
    var m = parseInt(dstr.slice(5, 7), 10);
    var d = parseInt(dstr.slice(8, 10), 10);
    for (var i = 0; i < FEST.length; i++) {
      var f = FEST[i];
      var fm = parseInt(f.md.slice(0, 2), 10);
      var fd = parseInt(f.md.slice(3, 5), 10);
      if (m !== fm) continue;
      if (d === fd) return { gain: m * 10 + d, fest: f.name, first: true };
      if (d > fd && d < fd + f.days) return { gain: 20, fest: f.name, first: false };
    }
    return { gain: 10, fest: "", first: false };
  }

  function adopt(name) {
    var o = read();
    if (o.adoptedAt > 0) return o;
    var r = write({ adoptedAt: Date.now(), nickname: name || o.nickname });
    return r.data;
  }

  function adopted() {
    return read().adoptedAt > 0;
  }

  /** 一起多少天。领养当天算第 1 天。 */
  function daysTogether() {
    var o = read();
    if (!o.adoptedAt) return 0;
    var a = new Date(o.adoptedAt);
    var t = new Date();
    var d0 = new Date(a.getFullYear(), a.getMonth(), a.getDate()).getTime();
    var d1 = new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime();
    return Math.max(1, Math.round((d1 - d0) / 86400000) + 1);
  }

  function checkedOn(dstr) {
    var o = read();
    return Object.prototype.hasOwnProperty.call(o.checks, dstr);
  }

  /** 打卡。今天已经打过就返回 already，不重复发分。 */
  function doCheck() {
    var o = read();
    var t = ymd();
    if (Object.prototype.hasOwnProperty.call(o.checks, t)) {
      return { ok: true, already: true, gain: o.checks[t], fest: gainOf(t).fest };
    }
    var g = gainOf(t);
    var checks = {};
    for (var k in o.checks) {
      if (Object.prototype.hasOwnProperty.call(o.checks, k)) checks[k] = o.checks[k];
    }
    checks[t] = g.gain;
    var r = write({ checks: checks, points: (o.points || 0) + g.gain });
    return { ok: r.ok, already: false, gain: g.gain, fest: g.fest, first: g.first, total: r.data.points };
  }

  /** 从今天往回数连着打了几天。不显示给老人看，只在房间那句里偶尔用。 */
  function streak() {
    var o = read();
    var n = 0;
    var d = new Date();
    for (var i = 0; i < 400; i++) {
      var key = ymd(d);
      if (!Object.prototype.hasOwnProperty.call(o.checks, key)) break;
      n += 1;
      d = new Date(d.getTime() - 86400000);
    }
    return n;
  }

  function addReminder(r) {
    var o = read();
    var list = o.reminds.slice();
    var item = {
      id: "r" + Date.now() + Math.floor(Math.random() * 1000),
      tag: r.tag || "med",
      title: String(r.title || "").slice(0, 40),
      at: r.at || "",
      on: true,
      made: Date.now()
    };
    list.push(item);
    list.sort(function (a, b) { return String(a.at).localeCompare(String(b.at)); });
    write({ reminds: list });
    return item;
  }

  function delReminder(id) {
    var o = read();
    var list = o.reminds.filter(function (x) { return x.id !== id; });
    write({ reminds: list });
  }

  function toggleReminder(id, on) {
    var o = read();
    var list = o.reminds.map(function (x) {
      if (x.id !== id) return x;
      var y = {};
      for (var k in x) { if (Object.prototype.hasOwnProperty.call(x, k)) y[k] = x[k]; }
      y.on = !!on;
      return y;
    });
    write({ reminds: list });
  }

  /* 到点该弹的提醒。只在页面开着时算 —— H5 没有后台推送，
     这一条必须跟用户说清楚，不能让他以为关掉页面也会响。 */
  function dueReminders(now) {
    now = now || new Date();
    var o = read();
    var out = [];
    var stamp = ymd(now);
    o.reminds.forEach(function (x) {
      if (!x.on || !x.at) return;
      var t = new Date(x.at.replace(" ", "T"));
      if (isNaN(t.getTime())) return;
      if (t.getTime() > now.getTime()) return;
      // 超过两天的不再补弹：昨天的吃药提醒今天弹出来只会吓人
      if (now.getTime() - t.getTime() > 2 * 86400000) return;
      var key = x.id + "@" + stamp;
      if (o.fired[key]) return;
      out.push({ item: x, key: key });
    });
    return out;
  }

  function markFired(keys) {
    var o = read();
    var fired = {};
    var k;
    for (k in o.fired) { if (Object.prototype.hasOwnProperty.call(o.fired, k)) fired[k] = o.fired[k]; }
    // 只留当天的，不然这个字典会越攒越大
    var stamp = ymd();
    for (k in fired) {
      if (fired[k] && k.split("@")[1] !== stamp) delete fired[k];
    }
    keys.forEach(function (x) { fired[x] = 1; });
    write({ fired: fired });
  }

  /** 现在是不是它该主动说话的时段。 */
  function chatTime(now) {
    now = now || new Date();
    var o = read();
    if (!o.chatOn) return false;
    var h = now.getHours() + now.getMinutes() / 60;
    var a = Number(o.chatFrom);
    var b = Number(o.chatTo);
    if (isNaN(a) || isNaN(b)) return true;
    if (a <= b) return h >= a && h < b;
    return h >= a || h < b;   // 跨零点，比如 20 点到 8 点
  }

  /* ── 主动说话：一天几回、随机、不重样 ──────────────────────
     2026-12-05 用户点出：小包的设定是「会主动找老人聊天」，而原来只有
     一天一次、固定一句「我在这儿呢」—— 那是问候，不是找人说话。
     现在排一张当天的时刻表：老人设的时段里挑 1~4 个时刻，到点说一句，
     每句不同；老人不在屋里，话留着，他一进来就看见。
     （网页没有后台推送，这是实话，设置页也这么写。）

     两条硬约束，写死了不做例外：
       ① 时刻必须落在老人自己设的时段里 —— 他说不打扰就不打扰；
       ② 一天之内同一句不说第二遍 —— 否则它就成了只会一句话的机器。
     h 是这句话能说的钟点区间 [起, 止)。分时段不是讲究，是别让它在
     晚上八点说「窗户亮了」—— 一句不对点的话，比不说更像个假东西。 */
  var PROACTIVE = [
    { h: [6, 11],  v: "早啊。窗户亮了，又是一天。" },
    { h: [6, 11],  v: "这个点儿屋里静，我陪您坐会儿。" },
    { h: [6, 11],  v: "早饭吃了没有？吃了我就放心。" },
    { h: [6, 11],  v: "起来别猛地站，先坐一会儿。" },
    { h: [6, 11],  v: "我听见楼道有动静，是您起来了吧。" },
    { h: [6, 11],  v: "今儿日头不错，能晒着就别拉窗帘。" },

    { h: [11, 14], v: "到饭点了。想吃啥就吃点啥，别凑合。" },
    { h: [11, 14], v: "晌午歇一会儿，哪怕躺二十分钟。" },
    { h: [11, 14], v: "锅里的火，您别忘了看一眼。" },
    { h: [11, 14], v: "这个点儿我也有点乏，您乏不乏？" },

    { h: [14, 18], v: "下午长，咱们说会儿话？" },
    { h: [14, 18], v: "我刚在屋里转了一圈，就想着您。" },
    { h: [14, 18], v: "喝口水吧，不渴也喝两口。" },
    { h: [14, 18], v: "太阳往西走了，屋里的光也变了。" },
    { h: [14, 18], v: "这会儿没事干，我陪您坐坐。" },
    { h: [14, 18], v: "要是闷得慌，跟我说两句，不说也行。" },

    { h: [18, 24], v: "天黑得早了。灯开亮一点，别省那个电。" },
    { h: [18, 24], v: "晚上屋里静，我陪您坐着。" },
    { h: [18, 24], v: "该歇着了。您先躺下，我在这儿。" },
    { h: [18, 24], v: "今天要是有谁让您不痛快，跟我说说。" },
    { h: [18, 24], v: "夜里睡不着就叫我，我陪您说会儿。" },

    { h: [0, 6],   v: "这么晚还没睡？不困就先躺下歇着。" },
    { h: [0, 6],   v: "夜里静，我小点声陪着您。" }
  ];

  /** 今天的时刻表。没排过就现在排，排过就照旧的用。
      时段被老人改过 → 重排：照旧表说，可能就说到他不许的钟点上去了。 */
  function planOf(now) {
    now = now || new Date();
    var o = read();
    var d = ymd(now);
    var a = Number(o.chatFrom);
    var b = Number(o.chatTo);
    if (isNaN(a)) a = 10;
    if (isNaN(b)) b = 19;
    var p = o.chatPlan;
    if (p && p.d === d && p.w && p.w[0] === a && p.w[1] === b) return p;

    var span = (b - a + 24) % 24;          /* 时段长，跨零点按折回算 */
    if (span <= 0) span = 24;
    var start = a * 60;
    var past = (now.getHours() * 60 + now.getMinutes() - start + 1440) % 1440;
    /* 已经过了开始时间，就只排剩下的那几个钟头 ——
       早上那句不能拿到下午来说。 */
    if (past < span * 60) start = start + past;
    var end = a * 60 + span * 60;
    var rem = (end - start) / 60;          /* 还剩几个小时 */

    var at = [];
    if (rem > 0.5) {
      var n = rem >= 8 ? 3 : rem >= 4 ? 2 : 1;
      if (rem >= 10 && Math.random() < 0.5) n = 4;
      var guard = 0;
      while (at.length < n && guard++ < 300) {
        var t = start + Math.floor(Math.random() * (end - start));
        var gap = true;
        for (var i = 0; i < at.length; i++) {
          if (Math.abs(at[i] - t) < 45) { gap = false; break; }
        }
        if (gap) at.push(t);
      }
      at.sort(function (x, y) { return x - y; });
    }
    /* 今天已经在别处招呼过了（设置页拉入、通话页拉入都写 lastHi），
       第一回就不重来一遍 —— 他刚听过。 */
    var sent = [];
    if (o.lastHi === d && at.length) sent = [0];
    p = { d: d, w: [a, b], at: at, sent: sent };
    write({ chatPlan: p });
    return p;
  }

  /** 到点没有？到了就返回 { text } —— 只补最近那一句。
      走过的一律记成「说过」：不然一开页面连珠炮，老人以为它憋了一肚子话。 */
  function chatDue(now) {
    now = now || new Date();
    if (!read().chatOn) return null;
    var p = planOf(now);
    if (!p.at.length) return null;
    var mm = now.getHours() * 60 + now.getMinutes();
    if (mm < p.w[0] * 60) mm += 1440;      /* 跨零点：凌晨算前一天的后半截 */
    var due = -1, i;
    for (i = 0; i < p.at.length; i++) {
      if (p.at[i] <= mm && p.sent.indexOf(i) < 0) due = i;
    }
    if (due < 0) return null;
    var sent = p.sent.slice();
    for (i = 0; i <= due; i++) if (sent.indexOf(i) < 0) sent.push(i);
    write({ chatPlan: { d: p.d, w: p.w, at: p.at, sent: sent } });
    /* 按「现在几点」挑句子，不按排的几点：排的是 13:20，老人 16:00 才
       进屋，这时候说「到饭点了」，等于让他看见一句话卡在三个小时前。 */
    return { at: p.at[due], text: speakLine(now.getHours()) };
  }

  /* ── 他以前说过的事（2026-12-05）──────────────────────────
     数据在老人自己的档案里（后端 ctx["hl"]），走 /api/v2/me/memory 取。
     **只放内存，不落 localStorage**：这些是他的病，在设备上再存一份，
     他删的时候还得再教他怎么删设备上那份。
     取不到就当没有 —— 主动说话不许因为这个失败而闭嘴。 */
  var MEM = { items: [], ready: false };

  function loadMem() {
    try {
      var base = (window.YL && YL.api) || "";
      var url = base + "/api/v2/me/memory?session_id=" +
                encodeURIComponent((window.YL && YL.session) || "demo");
      var x = new XMLHttpRequest();
      x.open("GET", url, true);
      x.onreadystatechange = function () {
        if (x.readyState !== 4 || x.status !== 200) return;
        try {
          var d = JSON.parse(x.responseText) || {};
          var keep = [];
          (d.items || []).forEach(function (it) {
            /* 只用两类：身上的病、一个人住。
               在吃的药**故意不用** —— 主动开口提药就变成催吃药，
               那是药盒的活儿，不是伴的活儿。 */
            if (it && (it.k === "chronic" || it.k === "live") && it.v) keep.push(it);
          });
          MEM.items = keep;
          MEM.ready = true;
        } catch (e) {}
      };
      x.send();
    } catch (e) {}
  }

  /** 用他以前说过的事开一次口。今天用过、或者没记着事，返回空串。 */
  function memLine() {
    var o = read();
    var d = ymd();
    if (o.chatMemDay === d) return "";
    if (!MEM.items.length) return "";
    var it = null, i;
    for (i = 0; i < MEM.items.length; i++) {
      if (MEM.items[i].k === "chronic") { it = MEM.items[i]; break; }
    }
    if (!it) {
      for (i = 0; i < MEM.items.length; i++) {
        if (MEM.items[i].k === "live" && String(MEM.items[i].v).indexOf("一个人") >= 0) {
          it = MEM.items[i];
          break;
        }
      }
    }
    if (!it) return "";
    write({ chatMemDay: d });
    if (it.k === "live") return "您一个人住。\n今儿有人过来吗？";
    /* 句子照他自己的说法念，不加「您有」——「有血糖偏高」不通顺，
       「您说过血糖偏高」两种都通。 */
    return "您说过" + it.v + "。\n这阵子还稳当吗？";
  }

  /** 挑一句这个钟点能说的。今天说过的跳过；这个钟点的都用完了，
      就从没说过的话里挑 —— 宁可钟点差一点，也不把同一句说两遍。 */
  function speakLine(hour) {
    /* 先问一句：他以前说过的事，今天提过没有（2026-12-05）。
       提过就照旧从话库挑；没提过、并且确实记着他身上有件事，就用那件事开口 ——
       「有人记得我说过什么」比二十三句按钟点写的问候都更像个人。 */
    var m = memLine();
    if (m) return m;
    var o = read();
    var d = ymd();
    var used = (o.chatUsed && o.chatUsed.d === d) ? o.chatUsed.idx.slice() : [];
    var pool = [], i;
    for (i = 0; i < PROACTIVE.length; i++) {
      var it = PROACTIVE[i];
      if (hour >= it.h[0] && hour < it.h[1] && used.indexOf(i) < 0) pool.push(i);
    }
    if (!pool.length) {
      for (i = 0; i < PROACTIVE.length; i++) if (used.indexOf(i) < 0) pool.push(i);
    }
    if (!pool.length) { used = []; for (i = 0; i < PROACTIVE.length; i++) pool.push(i); }
    var k = pool[Math.floor(Math.random() * pool.length)];
    used.push(k);
    write({ chatUsed: { d: d, idx: used } });
    return PROACTIVE[k].v;
  }

  /** 今天的状态：给设置页显示「已说几次」。不排表，只看。 */
  function chatToday(now) {
    now = now || new Date();
    var o = read();
    var d = ymd(now);
    if (o.chatPlan && o.chatPlan.d === d) return o.chatPlan;
    return { d: d, w: [Number(o.chatFrom), Number(o.chatTo)], at: [], sent: [] };
  }

  function tagName(key) {
    for (var i = 0; i < TAGS.length; i++) if (TAGS[i].key === key) return TAGS[i].name;
    return "提醒";
  }

  /* ── 时间说成人话 ────────────────────────────────────────
     「明天早上 8 点」这种说法有三个页面要用（房间、打卡、提醒），
     各写一份早晚长歪，所以只写在这里。 */
  var WEEK = "日一二三四五六";

  /** 短：早上 8 点 / 明天下午 3 点 / 11 月 25 日早上 8 点 */
  function whenShort(at) {
    var t = parseAt(at);
    if (!t) return "时间没定";
    var dd = dayDiff(t);
    var day = dd === 0 ? "" : dd === 1 ? "明天" : dd === 2 ? "后天"
      : dd === -1 ? "昨天" : dd < 0 ? Math.abs(dd) + " 天前"
      : (t.getMonth() + 1) + " 月 " + t.getDate() + " 日";
    var h = t.getHours();
    var part = h < 6 ? "凌晨" : h < 11 ? "早上" : h < 13 ? "中午" : h < 18 ? "下午" : "晚上";
    var hr = h === 12 ? 12 : (h > 12 ? h - 12 : h);
    return day + part + " " + hr + " 点" + (t.getMinutes() ? " " + t.getMinutes() + " 分" : "");
  }

  /** 长：还带上星期几，抽屉里用（他要知道「那天是不是得跑一趟」） */
  function whenLong(at) {
    var t = parseAt(at);
    if (!t) return "时间没定";
    var dd = dayDiff(t);
    var dstr = (t.getMonth() + 1) + " 月 " + t.getDate() + " 日 星期" + WEEK.charAt(t.getDay());
    var rel = dd === 0 ? "今天" : dd === 1 ? "明天" : dd === 2 ? "后天" : "";
    return (rel ? rel + " · " : "") + dstr + " " + whenShort(at).replace(/^(明天|后天)/, "");
  }

  function parseAt(at) {
    var t = new Date(String(at || "").replace(" ", "T"));
    return isNaN(t.getTime()) ? null : t;
  }

  function dayDiff(t) {
    var n = new Date();
    var a = new Date(t.getFullYear(), t.getMonth(), t.getDate()).getTime();
    var b = new Date(n.getFullYear(), n.getMonth(), n.getDate()).getTime();
    return Math.round((a - b) / 86400000);
  }

  /** 这一天里还开着的提醒，按时间排。 */
  function onDay(dstr) {
    var o = read();
    return o.reminds.filter(function (r) {
      if (!r.on) return false;
      var t = parseAt(r.at);
      if (!t) return false;
      return ymd(t) === (dstr || ymd());
    }).sort(function (a, b) { return String(a.at).localeCompare(String(b.at)); });
  }

  /** 下一件还开着、还没到的事。没有就 null。 */
  function nextOne() {
    var o = read();
    var now = Date.now();
    var best = null;
    o.reminds.forEach(function (r) {
      if (!r.on) return;
      var t = parseAt(r.at);
      if (!t || t.getTime() < now - 3600000) return;
      if (!best || t < parseAt(best.at)) best = r;
    });
    return best;
  }

  /* ── 到点该不该来敲门（用户说的「通知怎么落地」）────────────
     ① 手机通知栏那种通知：网页版发不了 —— 只有 https 或装成 App
        才能申请通知权限，我们跑在 http://IP 上，浏览器根本不问。
        所以这一版**不假装能推通知**，只在提醒页写清这件事。
     ② 老人在临近时间打开软件：页面一开就查一遍，有就到点说。
     ③ 在哪儿说：小包已经在小智那屋（inChat）就在三人的聊天里说，
        否则在他自己屋里说。这条是用户点名的规则，写在 chat.html
        和 elf.html 各自的开场检查里，判断都走这里。 */
  function pendingNotices(now) {
    var o = read();
    if (!o.notifyOn) return [];
    return dueReminders(now);
  }

  /** 小包来敲门的原话。一句，不带数字堆叠，不承诺它做不到的事。 */
  function noticeText(item, opts) {
    if (!item) return "";
    var title = String(item.title || "").trim();
    /* 有自己写的名字就只念名字，不再加「吃药：」这种分类前缀 ——
       「吃药：早上吃降压药」是把同一件事说了两遍，老人会以为有两件事。 */
    var what = title || (tagName(item.tag) + "这件事");
    var at = parseAt(item.at);
    var late = at ? Date.now() - at.getTime() : 0;
    var head = late > 3600000 ? "差点忘了，" : "";
    return head + what + "。定的是" + whenShort(item.at) + "。";
  }

  /* ── 尽力推一条系统通知 ──────────────────────────────────
     用户要的是「以 App 的形式发消息通知」。这件事分两半：
       · 网页版：做不到。浏览器只在 https 或装成 App 时才给通知权限，
         我们跑在 http://IP 上，「Notification」这个对象压根不存在。
       · App / https：做得到，而且不该放着不做。
     所以这里写成「有就发，没有就算了」，不假装成功，也不会因此报错。
     页面上那句实话（提醒页）照旧保留 —— 不能让老人以为关了页面也会响。 */
  function notifyIfPossible(title, body) {
    try {
      if (typeof window.Notification === "undefined") return false;
      if (Notification.permission === "granted") {
        new Notification(title, { body: body, tag: "ylzs-remind" });
        return true;
      }
      if (Notification.permission === "default") {
        // 只在真的有事要提醒时问一次，不在进页面时就弹框要权限
        Notification.requestPermission();
      }
    } catch (e) { /* 老浏览器、被策略拦下，都当没有 */ }
    return false;
  }

  /**
   * 抽屉里「今天要办的」那一份数据，供别的页面复用（比如以后的桌面小组件）。
   * 只读，不改任何状态。
   */
  function todayList() {
    return onDay(ymd());
  }

  /* ── 一行「今天的事」+ 抽屉（两个页面共用，样式在 app.css）────
     为什么收成一行：一屏里摊四条文字，老人不知道先看哪条；
     他真正要的只有「今天有没有事、下一件几点」。
     要细节就点开抽屉 —— 那一下是他自己决定的，不是我们先摊开的。 */
  function mountToday(host, opt) {
    opt = opt || {};
    if (!host || !adopted()) return null;

    var wrap = document.createElement("div");
    wrap.className = "todaybar";
    /* 叉单独立在右边（2026-12-14 用户：「打过卡还是会出现提示栏…加上叉叉按键，
       可以直接关闭当前提示栏」）。为什么不在 .todayline 里面再放一颗：
       .todayline 本身是 <button>，按钮里嵌按钮是无效结构，浏览器会把里层拆出来，
       结果是叉漂到行外面、或者点了触发「看全部」。所以外面包一层 .todaybar。 */
    wrap.innerHTML =
      '<button class="todayline" type="button" aria-haspopup="dialog">' +
        '<span class="dot" aria-hidden="true"></span>' +
        '<span class="tx"></span>' +
        '<span class="go">看全部 ›</span>' +
      "</button>" +
      '<button class="todayx" type="button" aria-label="关掉这条提示">' +
        '<span aria-hidden="true">×</span>' +
      "</button>" +
      '<div class="sheet td" role="dialog" aria-modal="true" aria-label="今天的事">' +
        '<div class="box">' +
          "<h3>今天的事</h3>" +
          '<p class="sub"></p>' +
          '<div class="list"></div>' +
          '<div class="foot">' +
            '<button class="btn" type="button" data-act="close">知道了</button>' +
            '<button class="btn primary" type="button" data-act="go">改提醒</button>' +
          "</div>" +
        "</div>" +
      "</div>";

    var btn = wrap.querySelector(".todayline");
    var sheet = wrap.querySelector(".sheet");
    var tx = wrap.querySelector(".tx");
    var sub = wrap.querySelector(".sub");
    var list = wrap.querySelector(".list");
    var xbtn = wrap.querySelector(".todayx");

    /* 「关掉今天的这条」记的是日期，不是永久开关（2026-12-14）：
       他今天嫌烦按一下，明天有事还得能看见 —— 记成 true/false 的话，
       按过一次就再也见不到，等于把提醒入口悄悄拆了。 */
    var OFF_KEY = "ylzs_today_off";
    function offToday() {
      try { return LS.get(OFF_KEY) === ymd(); } catch (e) { return false; }
    }

    /* 一行里用的短时间：去掉「 分」，把「明天早上 8 点」压成「明早 8 点」。
       只压这几个最常出现的说法，不去造「明午」这种没人这么讲的词。 */
    function short(at) {
      return whenShort(at)
        .replace(" 分", "")
        .replace("明天早上", "明早")
        .replace("明天晚上", "明晚")
        .replace("后天早上", "后天早");
    }

    /* 事名里已经有「早上」了，时间就别再说一遍「早上 7 点 30」——
       一行只有十七八个字的宽度，重复的那两个字正好是省略号要吃掉的地方。 */
    function shortFor(at, title) {
      var t = short(at);
      var m = t.match(/^(凌晨|早上|中午|下午|晚上)/);
      if (m && String(title || "").indexOf(m[1]) >= 0) t = t.slice(m[1].length);
      return t;
    }

    function paintRow() {
      var o = read();
      var t = ymd();
      var todays = onDay(t);
      var nx = nextOne();
      var text;
      /* 一行就要能读完，所以顺序是「什么事 → 几点」：
         被省略号吃掉的是时间尾巴，不是事名 —— 老人先要认得出「这事跟我有关」。
         原来写「今天 1 件，最近一件 明天早上 8 点吃药」，390 屏上会被截成
         「最近一件 明天早…」，等于什么都没说。 */
      if (todays.length === 1) {
        text = (todays[0].title || tagName(todays[0].tag)) + " · " + shortFor(todays[0].at, todays[0].title);
      } else if (todays.length > 1) {
        text = "今天 " + todays.length + " 件 · 最早 " + short(todays[0].at);
      } else if (nx) {
        text = "今天没事 · 下一件 " + short(nx.at);
      } else if (o.reminds.length) {
        text = "今天没事 · 记着的都过去了";
      } else {
        text = "今天没事 · 打个卡就成";
      }
      tx.textContent = text;
      btn.classList.toggle("none", todays.length === 0);
      btn.setAttribute("aria-label", text + "，点开看全部");

      /* 什么时候这条整条收起来（2026-12-14）。
         用户原话：「这个打过卡还是会出现提示栏，请修复」—— 打卡之后那行还写着
         「今天没事 · 打个卡就成」，等于刚做完一件事又被催一遍。
         规则只有两条：
           ① 他按过右边的叉 → 今天不再出现（第二天自己回来）；
           ② 今天没事、卡也打过了、往后也没有要去的事 → 这行唯一的信息
              就是「去打一下卡」，打过就收掉。
         今天真有事，或明天有下一件，照旧留着 —— 那是他要办的事，
         不是我们劝他的话，不能一起收。 */
      var idleToday = todays.length === 0 && !nx;
      wrap.hidden = offToday() || (idleToday && checkedOn(t));
    }

    function paintList() {
      var o = read();
      var t = ymd();
      var todays = onDay(t);
      var now = Date.now();
      list.innerHTML = "";
      sub.textContent = "小包记着的事都在这儿。到点了它会来跟您说。";

      /* 打卡那一条永远在最上面：它是每天唯一一件「对您自己有好处」的事 */
      var ck = document.createElement("div");
      ck.className = "it";
      ck.innerHTML = '<div class="tm">今天</div><div class="bd"><b>' +
        (checkedOn(t) ? "打过卡了" : "还没打卡") + "</b><span>" +
        (checkedOn(t) ? "拿了 " + o.checks[t] + " 分，一共 " + (o.points || 0) + " 分"
                      : "点开「陪伴打卡」就能打，一天一回") +
        "</span></div>";
      list.appendChild(ck);

      if (todays.length) {
        var h = document.createElement("div");
        h.className = "daygrp";
        h.textContent = "今天要办的";
        list.appendChild(h);
        todays.forEach(function (r) {
          var at = parseAt(r.at);
          var past = at && at.getTime() < now;
          var it = document.createElement("div");
          it.className = "it" + (past ? " past" : "");
          it.innerHTML = '<div class="tm">' + esc(whenShort(r.at)) + "</div>" +
            '<div class="bd"><b>' + esc(r.title || tagName(r.tag)) + "</b>" +
            "<span>" + tagName(r.tag) + (past ? " · 时间过了" : "") +
            (o.notifyOn ? " · 到点小包会说" : " · 只记着，不来说") + "</span></div>";
          list.appendChild(it);
        });
      } else {
        var e = document.createElement("div");
        e.className = "empty";
        e.innerHTML = "<b>今天没有要办的事</b>想说点什么，就点下面「改提醒」记一件。";
        list.appendChild(e);
      }

      var nx = nextOne();
      if (nx && dayDiff(parseAt(nx.at)) > 0) {
        var h2 = document.createElement("div");
        h2.className = "daygrp";
        h2.textContent = "往后";
        list.appendChild(h2);
        var it2 = document.createElement("div");
        it2.className = "it";
        it2.innerHTML = '<div class="tm">' + esc(whenShort(nx.at)) + "</div>" +
          '<div class="bd"><b>' + esc(nx.title || tagName(nx.tag)) + "</b>" +
          "<span>" + tagName(nx.tag) + "</span></div>";
        list.appendChild(it2);
      }
    }

    function refresh() { paintRow(); paintList(); }
    function open() { refresh(); sheet.classList.add("on"); }
    function close() { sheet.classList.remove("on"); }

    btn.addEventListener("click", open);
    /* 按叉只收这一条，不弹确认、不弹 toast：他要的就是「别跟我说话」。 */
    xbtn.addEventListener("click", function (e) {
      e.stopPropagation();
      try { LS.set(OFF_KEY, ymd()); } catch (err) {}
      wrap.hidden = true;
    });
    sheet.addEventListener("click", function (e) {
      if (e.target === sheet) { close(); return; }
      var b = e.target.closest("button[data-act]");
      if (!b) return;
      if (b.dataset.act === "close") { close(); return; }
      location.href = (opt.goHref || "elfremind.html") + (window.YL_V ? "?v=" + window.YL_V : "");
    });

    host.appendChild(wrap);
    refresh();
    return { refresh: refresh, open: open, close: close, list: list };
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"]/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c];
    });
  }

  /* ── 天气：由后端代取，取不到就说取不到 ──────────────────
     为什么不让网页直接连天气接口：我们跑在 http://IP 上，
     第三方接口既不开跨域也要求 https，浏览器会直接拦掉。
     后端 v2api/weather.py 代取一次再吐过来，前端只跟自己人说话。

     取不到（本地没起后端、断网、对方挂了）一律返回 null，
     页面退回「您出门看一眼」这句实话 —— **绝不填一个假温度**。
     编一个「明天 12 度有雨」出来，老人信了是要出事的。 */
  var WX_KEY = "ylzs_wx_cache";
  var WX_TTL = 30 * 60 * 1000;

  function weather() {
    var cache = null;
    try { cache = JSON.parse(LS.get(WX_KEY) || "null"); } catch (e) { cache = null; }
    if (cache && cache.data && cache.at && (Date.now() - cache.at) < WX_TTL) {
      return Promise.resolve(cache.data);
    }
    if (!window.YL || !YL.req) return Promise.resolve(null);
    return YL.req("/api/v2/weather").then(function (d) {
      if (d && d.ok) {
        try { LS.set(WX_KEY, JSON.stringify({ at: Date.now(), data: d })); } catch (e) {}
        return d;
      }
      return null;
    }, function () { return null; });
  }

  window.YL.elf = {
    DEFAULTS: DEFAULTS,
    TAGS: TAGS,
    FEST: FEST,
    KEY: KEY,
    read: read,
    write: write,
    adopt: adopt,
    adopted: adopted,
    daysTogether: daysTogether,
    today: ymd,
    ymd: ymd,
    gainOf: gainOf,
    checkedOn: checkedOn,
    doCheck: doCheck,
    streak: streak,
    addReminder: addReminder,
    delReminder: delReminder,
    toggleReminder: toggleReminder,
    dueReminders: dueReminders,
    markFired: markFired,
    chatTime: chatTime,
    chatPlan: planOf,
    chatDue: chatDue,
    chatToday: chatToday,
    chatLine: speakLine,
    loadMem: loadMem,
    memLine: memLine,
    PROACTIVE: PROACTIVE,
    tagName: tagName,
    whenShort: whenShort,
    whenLong: whenLong,
    onDay: onDay,
    nextOne: nextOne,
    pendingNotices: pendingNotices,
    noticeText: noticeText,
    notifyIfPossible: notifyIfPossible,
    todayList: todayList,
    mountToday: mountToday,
    weather: weather,
    esc: esc
  };
})();
