/* 结构与交互校验（jsdom）：不依赖网络，直接跑页面脚本。
   2026-11-19 版：小智页改成「标题居中可点 + 右二键 + 五格功能面板」，
   另加设置页、打电话页、陪伴浏览页三页的断言。
   跑法：NODE_PATH=<node_modules> node deploy/check_ui.js */
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");

const ROOT = "D:/ylzs-v2/web";
const APP = fs.readFileSync(path.join(ROOT, "assets/app.js"), "utf8");
// elf.html / elfset.html 依赖 assets/elf.js 挂出的 YL.elf。
// jsdom 不会加载 <script src>，原来只注入了 app.js，
// 于是 elf.html 里 `window.YL.elf` 是 undefined，一行守卫就把整页脚本炸掉 ——
// 报的是「今天这一条为空」，其实产品本身没坏，是校验脚本少喂了一个文件。
const ELF = fs.readFileSync(path.join(ROOT, "assets/elf.js"), "utf8");
const results = [];

/* seed：预置 localStorage（2026-12-10）。
   「我的帖子」按本机记下的 id 反查后端，没有登录 —— 所以这条链要验，
   就必须先把「这台手机发过哪几条」塞进去，否则测的永远是空列表那一路。 */
function load(spec, mock, seed) {
  const file = spec.split("?")[0];
  const html = fs.readFileSync(path.join(ROOT, file), "utf8");
  const errors = [];
  const dom = new JSDOM(html, {
    url: "http://localhost/" + spec,
    runScripts: "dangerously",
    pretendToBeVisual: true,
    beforeParse(win) {
      // 默认没网：验证的是「取不到官方内容时，页面说没说真话」。
      // 传了 mock 就按 mock 回 —— 那是「官网取到了」那条路。
      // 顺手记下最后一条请求地址：换范围到底有没有真的去取，只能看这个。
      const baseFetch = mock || (() => Promise.reject(new Error("no network")));
      win.fetch = (u, o) => {
        try { win.__lastFetchUrl = String(u); } catch (e) {}
        return baseFetch(u, o);
      };
      win.matchMedia = () => ({ matches: false, addListener() {}, removeListener() {} });
      win.scrollTo = () => {};
      win.HTMLElement.prototype.scrollIntoView = () => {};
      // jsdom 不加载外部 <script>，手动注入共享脚本，等价于浏览器里的 <script src>
      win.eval(APP);
      // seed 必须在注入页面脚本之前落地：页面一进来就读它
      if (seed) {
        Object.keys(seed).forEach((k) => {
          try {
            if (seed[k] === null) win.localStorage.removeItem(k);
            else win.localStorage.setItem(k, seed[k]);
          } catch (e) {}
        });
      }
      // phone.html 也要喂：通话页的「拉入小包」读写的就是 elf.js 那一份状态。
      // 少了它，页面上 `window.YL.elf` 是 undefined，按钮点了什么都不发生，
      // 而报出来的会是一串「没弹卡片 / inChat 没写」，看着像产品坏了。
      if (/^elf/.test(file) || file === "phone.html") win.eval(ELF);
      // elf.html 里有两道守卫（head 里一道、body 脚本开头一道）：
      // 没领养就直接 location.replace 去 elfadopt.html，后面所有初始化都不执行。
      // 真机上这是对的（新手机第一次进来就该去领养），但校验要验的是「领养之后」的样子，
      // 所以除领养页本身外，先把已领养状态放进 localStorage。
      // 不预置的话，报出来的是「防骗课堂是空的」，看着像产品坏了。
      if (/^elf/.test(file) && file !== "elfadopt.html") {
        try {
          /* seed 里已经给了完整状态就不要再盖掉（2026-12-14）：
             「打过卡那条会不会收起来」必须带着 checks 进页面才测得到，
             这里无条件 setItem 会把 checks 冲掉，结果永远测的是「没打卡」。 */
          if (!win.localStorage.getItem("ylzs_elf_v1")) {
            win.localStorage.setItem("ylzs_elf_v1", JSON.stringify({
              adoptedAt: Date.now() - 86400000 * 30,
              nickname: "小包",
            }));
          }
        } catch (e) {}
      }
      win.addEventListener("error", (e) => errors.push(String(e.error || e.message)));
    },
  });
  return { dom, errors };
}

const wait = (ms) => new Promise((r) => setTimeout(r, ms));
function ok(r, cond, msg) { (cond ? r.pass : r.fail).push(msg); }

async function run(file, fn, mock, seed) {
  const { dom, errors } = load(file, mock, seed);
  const r = { file, errors, pass: [], fail: [] };
  try {
    await fn(dom.window.document, dom.window, r);
  } catch (e) {
    r.fail.push("检查抛错: " + e.message);
  }
  results.push(r);
  dom.window.close();
}

/* 假接口：按路径片段分流，回一个「长得像 fetch 响应」的对象。
   YL.req 只用到 ok / json()，不需要真的 Response。 */
function mockFetch(map) {
  return (url) => {
    const u = String(url);
    for (const k of Object.keys(map)) {
      if (u.indexOf(k) >= 0) {
        return Promise.resolve({ ok: true, status: 200, json: async () => map[k] });
      }
    }
    return Promise.reject(new Error("no mock for " + u));
  };
}

const tabsOf = (doc) =>
  [...doc.querySelectorAll(".tabbar a")].map((a) => a.textContent.replace(/[^\u4e00-\u9fa5]/g, ""));

(async function () {
  /* ── 小智页 ───────────────────────────────────────────── */
  await run("chat.html", async (doc, win, r) => {
    const bar = doc.querySelector(".topbar");
    const title = doc.getElementById("title");    ok(r, !!title && title.classList.contains("tcenter"), "标题是居中按钮（tcenter）");
    ok(r, title.textContent.replace(/\s/g, "").indexOf("小智") === 0, "标题写的是「小智」");
    /* 顶栏最后一个可点元素必须是播报开关；标题是绝对定位，不参与排序 */
    const buttons = [...bar.querySelectorAll("button, a")].filter((n) => n.id !== "title");
    ok(r, buttons[buttons.length - 1].id === "speak", "最右是播报开关");
    /* 360px 宽的手机上，顶栏左边「社区」+ 右边两个 64px 键会把居中标题挤到
       重叠，点「灵」的左边会跳进设置页。所以右上只留一个键。 */
    ok(r, !doc.getElementById("elfentry"), "顶栏不再挂「灵」（避免和居中标题重叠）");
    ok(r, buttons.length === 2, "顶栏可点项 = 社区 + 播报，共 " + buttons.length);

    /* 开场（2026-12-04 晚）：一条气泡 + 一张「点一条，我细讲」的五格卡。
       为什么钉这个：原来四条气泡在**最大字号档**下要两屏，一滚第一条就被挤出屏幕，
       老人睁眼看见的反而是最不重要的那句 —— 用户说的「本末倒置」只是换了个地方犯。
       这里守住三件事：卡在、五行齐全、顺序是「社区→陪您办→输入框菜单→小精灵→字号」。
       2026-12-10 真机实测后改名：街坊→社区（老人说的是社区／我们小区）、
       办事→陪您办（办事是服务不是按钮，写「办事」像替他办）、
       点＋→输入框菜单（「点＋」只有我们自己看得懂）。
       每行点下去问什么，由 tools/eval_social.py 的「开场引到的四个地方」守着。 */
    await wait(900);
    const fcard = doc.querySelector(".msgs .fcard");
    ok(r, !!fcard, "开场有功能卡（不是四条气泡）");
    const frows = fcard ? [...fcard.querySelectorAll(".frow")] : [];
    ok(r, frows.length === 5, "功能卡 = " + frows.length + " 行（应 5）");
    const fheads = frows.map((b) => (b.querySelector(".fn") || {}).textContent || "");
    ok(r, fheads.join(",") === "社区,陪您办,输入框菜单,小精灵,字号", "五格顺序 = " + fheads.join(","));
    ok(r, !!fcard && /功能区域/.test(fcard.textContent), "卡上写着「功能区域」（跟欢迎语同一个词）");
    ok(r, !!fcard && fcard.textContent.indexOf("AI") < 0, "卡上不出现「AI」（老人看不懂）");

    const spk0 = doc.getElementById("speak");
    ok(r, !!spk0.querySelector("svg"), "播报开关用内联 SVG 图标（不依赖表情字体）");
    ok(r, spk0.textContent.indexOf("开") >= 0, "播报开着时写「开」");
    /* 点一下必须真的变：图标、文字、存储三处一起变 */
    spk0.click();
    ok(r, spk0.getAttribute("aria-pressed") === "false" && spk0.textContent.indexOf("关") >= 0,
       "点播报键后变「关」");
    ok(r, win.localStorage.getItem("ylzs_speak") === "off", "播报关掉已落 localStorage");
    spk0.click();
    ok(r, spk0.getAttribute("aria-pressed") === "true", "再点一次恢复开");

    ok(r, !doc.querySelector(".fabplus"), "右下角加号圆键已撤掉");
    ok(r, !doc.getElementById("drawer"), "旧抽屉已撤掉");

    /* 官网卡片：后端回传 open_url 时必须出一张卡，而不是一句「正在打开」。
       卡片上要有域名 —— 老人不核对，但旁边的儿女会看。 */
    try {
      win.YL.linkCard({
        url: "https://www.301hospital.com.cn/",
        title: "中国人民解放军总医院",
        official: true,
        source: "国家卫健委",
      });
      const card = doc.querySelector(".msgs .linkcard");
      ok(r, !!card, "open_url 渲染成官网卡片");
      ok(r, card && card.querySelector(".lc-u").textContent.indexOf("301hospital.com.cn") >= 0,
         "卡片上写着域名");
      ok(r, card && card.querySelector(".lc-b").textContent === "官网", "卡片上标了「官网」");
      ok(r, card && card.querySelector(".lc-go").textContent.length > 0, "卡片有可点的提示");
    } catch (e) {
      ok(r, false, "官网卡片渲染失败：" + e.message);
    }

    /* 输入行：输入框 + 右起第一（语音/发送）+ 最右（＋） */
    ok(r, !!doc.querySelector(".composer input"), "有输入框");
    ok(r, !!doc.querySelector(".composer .vbtn"), "右起第一是语音键");
    ok(r, !!doc.querySelector(".composer .mbtn"), "最右是功能面板键");
    ok(r, !doc.querySelector(".composer .swap"), "旧的左侧切换键已撤掉");
    ok(r, doc.querySelector(".composer .vbtn svg"), "空输入时语音键显示话筒图标（SVG）");

    /* 打字 → 语音键变发送 → 点它发出 */
    const input = doc.querySelector(".composer input");
    input.value = "我头晕";
    input.dispatchEvent(new win.Event("input", { bubbles: true }));
    const vb = doc.querySelector(".composer .vbtn");
    ok(r, vb.classList.contains("sending") && vb.textContent === "发送", "有字时语音键变「发送」");
    vb.click();
    await wait(80);
    const said = [...doc.querySelectorAll(".msgs .msg.me .bubble")].map((b) => b.textContent);
    ok(r, said.indexOf("我头晕") >= 0, "点发送后出现在对话里");
    ok(r, !input.value, "发完清空输入框");

    /* 功能面板：三格 + 一整行「打电话」+ 下面四个常驻入口。
       2026-11-24 按实测删过两格（打给家里人 / 发位置），都是我们做不了的事。
       2026-12-04 用户要求加回「打电话」，但它跟被删的那个**不是一件事**：
         删掉的「打给家里人」= 替老人拨真人号码 —— 我们没有这个能力，所以仍然不许回来；
         加回来的「打电话」= 跟小智语音聊天，跳 phone.html?talk=1，每句都念出来。
       所以这里拆成三条：这个键要在、文案不能是「打给家里人」、发位置仍然不许回来。 */
    ok(r, !!doc.getElementById("fmenu"), "有功能面板");
    const acts = [...doc.querySelectorAll("#fmenu button[data-act]")].map((b) => b.dataset.act);
    const three = acts.filter((a) => ["album", "camera", "file"].indexOf(a) >= 0);
    ok(r, three.join(",") === "album,camera,file", "三格顺序 = " + three.join(","));
    ok(r, acts.indexOf("call") >= 0, "有「打电话」（跟小智语音聊天，2026-12-04 加）");
    ok(r, doc.getElementById("fmenu").textContent.indexOf("打给家里人") < 0,
       "面板里没有「打给家里人」（不替老人拨号）");
    ok(r, acts.indexOf("loc") < 0, "「发位置」已删（http 下拿不到定位）");
    ok(r, acts.indexOf("pay") >= 0 && acts.indexOf("memo") >= 0 && acts.indexOf("elf") >= 0,
       "办事/记一下/小精灵 仍在（不随抽屉一起消失）");
    ok(r, acts.indexOf("fraud") < 0, "「有人骗我」入口已删（改由小精灵按天推）");
    ok(r, doc.getElementById("fmenu").textContent.indexOf("有人骗我") < 0, "面板里没有「有人骗我」四个字");
    doc.querySelector(".composer .mbtn").click();
    ok(r, doc.getElementById("fmenu").classList.contains("on"), "点＋展开面板");
    ok(r, doc.querySelector(".composer .mbtn").getAttribute("aria-expanded") === "true", "＋按钮标明已展开");
    doc.querySelector("#fmenu button[data-act='pay']").click();
    await wait(80);
    ok(r, !doc.getElementById("fmenu").classList.contains("on"), "选完面板自动收起");

    /* 2026-12-11 真机：「我要办事还不是小窗，还是老套路」。
       老套路＝往对话里塞三个按钮 + 点完跳整页。现在改成开页面内小窗。
       这里拆成三层验：①入口走真链路、②小窗真能开而且三格齐、③逐步走到底。 */

    /* ① 入口：面板那颗「陪您办」调的是 handle("我要办事")，不自己编回复。
       判据用源码：前端替后端说话是这个项目最忌的一条，
       而 jsdom 里 fetch 是断的，行为上看不出"谁说的"——只能盯代码。 */
    const APP_SRC = APP;
    ok(r, /act === "pay"[\s\S]{0,600}handle\("我要办事"\)/.test(APP_SRC),
      "「陪您办」走真链路（handle(\"我要办事\")），不自己 push 假回复");
    ok(r, !/act === "pay"[\s\S]{0,600}chips\(/.test(APP_SRC),
      "点了办事不再往对话里塞三个选项按钮（反证）");

    /* ② 浮层：只在老人答应之后出现，里面不再有「三格业务」
       （2026-12-11 晚二次改版。用户原话：「这些全不要，具体软件一换，
       如微信缴费换支付宝，直接全没用了。」） */
    const winW = doc.defaultView;
    ok(r, typeof winW.YL.svcWin === "object" && typeof winW.YL.svcWin.open === "function",
      "浮层有可调的入口（自检用）");
    ok(r, !doc.getElementById("svcwin"), "一开始没有浮层（没答应开就不该冒出来）");
    winW.YL.svcWin.open("第二步，共五步。\n进去以后点「电费」这一格。");
    await wait(40);
    const svc = doc.getElementById("svcwin");
    ok(r, !!svc && !svc.hidden, "浮层能开出来");
    ok(r, svc && svc.classList.contains("on"), "浮层有打开态（CSS 靠它做抽屉）");
    ok(r, !svc.querySelector(".svcpick"), "浮层里没有三格业务（用户否掉的那套）");
    ok(r, !svc.querySelector(".svcprog"), "没有「第 X 步 / 共 4 步」那种写死进度的条");
    ok(r, ((svc.querySelector(".svcstep span") || {}).textContent || "").indexOf("电费") >= 0,
      "浮层正文是后端这一句，不是本地另编的");
    ok(r, ((svc.querySelector(".svcstep span") || {}).textContent || "").indexOf("第二步") < 0,
      "「第几步」由后端说，浮层不自己数");
    ok(r, !!svc.querySelector("[data-a='next']"), "浮层里有「好了」");
    ok(r, !!svc.querySelector(".svcx"), "浮层有关闭键");
    winW.YL.svcWin.close();
    await wait(30);
    ok(r, doc.getElementById("svcwin").hidden === true, "收得起来");

    /* ③ 源码级：浮层不自己判步（那等于第二套真源），
       而且三格的痕迹要清干净 —— 留一行都会在某个分支把旧界面弹出来。 */
    ok(r, /data-a[\s\S]{0,700}handle\("好了"\)/.test(APP_SRC),
      "浮层的「好了」走同一条对话链路，不自己判下一步");
    ok(r, APP_SRC.indexOf("svcpick") < 0, "app.js 里没有 svcpick（三格）残留（反证）");
    ok(r, APP_SRC.indexOf("openSvc(") < 0, "app.js 里没有 openSvc 残留（反证）");
    ok(r, APP_SRC.indexOf("params.win") < 0, "app.js 里没有 params.win 分支残留（反证）");

    /* 每条消息：头像 → 气泡 → 喇叭，喇叭在气泡外侧（2026-11-20 改）。
       自己的那条靠 row-reverse 镜像，DOM 顺序不变，喇叭落在气泡左边。 */
    const m0 = doc.querySelector(".msgs .msg");
    ok(r, !!m0.querySelector(".avatar"), "消息有头像");
    ok(r, !!m0.querySelector(".say"), "消息有喇叭键");
    ok(r, !!m0.querySelector(".bubble"), "消息有气泡");
    ok(r, !!m0.querySelector(".say svg"), "喇叭键用内联 SVG");
    ok(r, !!m0.querySelector(".avatar svg"), "小智头像是画出来的脸，不是字");
    const kids = [...m0.children].map((n) => n.className.split(" ")[0]);
    ok(r, kids.join(",") === "avatar,bubble,say", "小智那条是 头像→气泡→喇叭：" + kids.join(","));
    const meMsg = doc.querySelector(".msgs .msg.me");
    const meKids = [...meMsg.children].map((n) => n.className.split(" ")[0]);
    ok(r, meKids.join(",") === "avatar,bubble,say", "自己的那条同样顺序（镜像后喇叭在左）：" + meKids.join(","));

    ok(r, !doc.querySelector(".quickbar"), "快捷胶囊已撤掉");
    ok(r, JSON.stringify(tabsOf(doc)) === JSON.stringify(["社区", "小智", "我的"]), "tab 顺序 社区/小智/我的");
  });

  /* ── 小智设置页 ───────────────────────────────────────── */
  await run("settings.html", async (doc, win, r) => {
    /* 2026-12-13：音色两个按钮撤了。断言要跟着反过来写 ——
       原来查「有」，现在查「没有」。只删旧断言不补新断言，
       下次谁把这两个按钮加回来，一条都不会响（第 8 条：加了功能必须加断言，
       删了功能也必须加断言，否则删掉这件事本身没人守）。 */
    ok(r, !doc.querySelector('.seg[data-key="voice"]'), "音色两个按钮已撤（改不了的不摆出来）");
    ok(r, !doc.getElementById("tryvoice"), "「听一句」已撤（它原本只是试那个改不了的嗓子）");
    ok(r, !!doc.querySelector('.seg[data-key="dialect"]'), "有方言");
    // 和 v2api/sis.py 的 PROP 表一一对应：普通话 + 三种方言模型，外加「自动」。
    // 原来这里写的是 henan —— SIS 没有河南话模型，页面摆了老人选了也识别不了，
    // 那是骗人的选项。郑州老人说河南话，这条只能靠普通话模型兜着，材料里已交代。
    const d = [...doc.querySelectorAll('.seg[data-key="dialect"] button')].map((b) => b.dataset.v);
    ok(r, d.join(",") === "auto,mandarin,sichuan,cantonese,shanghai", "方言五档 = " + d.join(","));

    const fsBtns = [...doc.querySelectorAll('.seg[data-key="fs"] button')].map((b) => b.dataset.v);
    ok(r, fsBtns.join(",") === "s,m,l,xl,xxl", "字号五档 = " + fsBtns.join(","));
    doc.querySelector('.seg[data-key="fs"] button[data-v="xxl"]').click();
    ok(r, doc.documentElement.getAttribute("data-fs") === "xxl", "点「超大」后 html[data-fs] 变 xxl");
    ok(r, win.localStorage.getItem("ylzs_fs") === "xxl", "字号已落 localStorage（其他页面跟着变）");

    ok(r, doc.querySelectorAll("#bgs button").length === 6, "背景库六张");
    doc.querySelector('#bgs button[data-v="p3"]').click();
    ok(r, win.localStorage.getItem("ylzs_bg") === "p3", "选背景已落库");
    ok(r, !!doc.getElementById("bgprev"), "有背景预览（选完当场能看见，不用切页）");
    ok(r, !!doc.getElementById("bgfile"), "有自传背景的 file 入口");

    ok(r, !!doc.getElementById("q") && !!doc.getElementById("hits"), "有聊天记录搜索");

    /* 搜一条真的历史：先写一条进去再搜 */
    win.localStorage.setItem("ylzs_log", JSON.stringify([
      { t: Date.now(), w: "me", x: "我今天头晕" },
      { t: Date.now(), w: "ai", x: "是转圈那种晕吗" },
    ]));
    doc.getElementById("q").value = "头晕";
    doc.getElementById("qbtn").click();
    await wait(50);
    ok(r, doc.querySelectorAll("#hits .hit").length === 1, "搜「头晕」命中 1 条");
    doc.getElementById("q").value = "挂号";
    doc.getElementById("qbtn").click();
    await wait(50);
    ok(r, doc.querySelectorAll("#hits .hit").length === 0, "搜不到时不出假结果");
  });

  /* ── 打电话页 ─────────────────────────────────────────── */
  await run("phone.html", async (doc, win, r) => {
    ok(r, doc.querySelectorAll("#pad button[data-k]").length === 12, "数字键盘 12 键");
    const picks = [...doc.querySelectorAll("#picks button[data-pick]")].map((b) => b.dataset.pick);
    ok(r, picks.join(",") === "1,2,3", "三个选项 = 1讲解/2聊天/3办事");
    doc.querySelector('#pad button[data-k="1"]').click();
    doc.querySelector('#pad button[data-k="3"]').click();
    doc.querySelector('#pad button[data-k="8"]').click();
    ok(r, doc.getElementById("num").textContent === "138", "按数字后号码显示 138");
    doc.getElementById("del").click();
    ok(r, doc.getElementById("num").textContent === "13", "删一位");
    doc.querySelector('#picks button[data-pick="3"]').click();
    ok(r, !doc.getElementById("biz").classList.contains("hide"), "按 3 进入办事面板");
    doc.querySelector('#cat button[data-k="reg"]').click();
    ok(r, !doc.getElementById("askcard").classList.contains("hide"), "选挂号后问「要不要陪」");
    /* 拨号页（不是通话态）不该出现出口键 —— 那时还没在说话。 */
    ok(r, !doc.getElementById("done").offsetParent && !doc.getElementById("done").getClientRects().length,
       "拨号状态不显示出口键");
  });

  /* ── 通话页底部重做（2026-12-10 用户真机意见）─────────────────
     用户原话三条，逐条钉：
       ①「说完了」指代不清楚，老人会误以为自己发言完毕、要点这个才得到回复
         → 改成「结束通话」；
       ②「打电话页面就不要键盘了，直接留语音输入就可以」
         → 不再挂文字输入框，也不挂那颗「＋」；
       ③「说话时需有波形跳动的 UI 提示」
         → 录音时有随声音起伏的一排条，不说话时收起来。 */
  await run("phone.html?talk=1", async (doc, win, r) => {
    const done = doc.getElementById("done");
    ok(r, !!done && (done.textContent || "").trim() === "结束通话",
       "出口写「结束通话」，不是「说完了」");
    /* 反证只看**可见元素**：body.textContent 会把内联 <script> 里的注释也算进去
       （第一版就是这么误报的 —— 注释里写着「原本文案是说完了」，判据就红了）。
       真正要守的是「屏幕上没有这三个字」，不是「源码里没有」。 */
    const vis = [...doc.querySelectorAll("button, p, h1, h2, h3, .hint, .lbl")]
      .map((n) => n.textContent || "").join("|");
    ok(r, vis.indexOf("说完了") < 0, "屏幕上的按钮和文字里没有「说完了」（反证）");

    ok(r, !doc.querySelector("#composer input"), "通话页没有键盘输入框（只留语音）");
    ok(r, !doc.querySelector("#composer .mbtn"), "也没有「＋」菜单（那个抽屉是打字时用的）");
    ok(r, !!doc.querySelector("#composer .vbtn"), "留了话筒键");

    const bars = doc.getElementById("wavebars");
    ok(r, !!bars, "有一排波形容器（说话时才出现）");
    ok(r, !!bars && bars.getAttribute("aria-hidden") === "true", "波形只是装饰，读屏跳过");
    const CSS = fs.readFileSync(path.join(ROOT, "assets", "app.css"), "utf8");
    ok(r, /\.wavebars/.test(CSS), "波形样式在共享样式表里（不是某一页私有）");
    ok(r, /@keyframes\s+wavebar/.test(CSS), "波形有跳动关键帧（不是一排不动的条）");
  });

  /* ── 通话页换脸 + 「拉入小包」（2026-12-05 用户要求）──────────────
     三件事少一件这个功能就是假的：
     ① 头像换成本体，不再是那个写着「智」字的圆牌；
     ② 中间那颗键是**真能按的按钮**，按下去状态真的写进 elf.js 的 inChat；
     ③ 没领养时不许假装拉进来了 —— 屋里根本没人，按钮却变「在听」，
        下一句问「小包在吗」，后端会按 inChat 答「在呢，就在旁边」，两句对不上。

     还要守一条老红线：键上写的名字必须跟它现在的名字一致。
     老人把「小包」改成「豆豆」，键还写「拉入小包」，等于把他指到墙上。 */
  await run("phone.html?talk=1", async (doc, win, r) => {
    const SRC = fs.readFileSync(path.join(ROOT, "phone.html"), "utf8");

    const face = doc.getElementById("callface");
    ok(r, !!face && /<svg/i.test(face.innerHTML), "通话头像是 SVG 本体（不是那个「智」字）");
    ok(r, !!face && (face.textContent || "").replace(/\s/g, "") === "", "头像里一个字都没有");
    const hint = doc.querySelector(".callhead .hint");
    ok(r, !!hint && (hint.textContent || "").trim() === "正在通话中", "副标题只有「正在通话中」");
    ok(r, SRC.indexOf("您说一句，我念一句") < 0, "不再解释「您说一句，我念一句」");
    ok(r, !!doc.querySelector(".callhead .live"), "有一颗粒子在一亮一亮（不然分不清连没连上）");

    const join = doc.getElementById("join");
    ok(r, !!join && join.tagName === "BUTTON", "中间那颗键是按钮，不是标题文字");
    ok(r, /\.phone \.joinbtn \{ display: none/.test(SRC), "拨号态不显示（还没跟谁通话，谈不上拉入）");
    ok(r, /\.phone\.talkmode \.joinbtn \{[^}]*display:\s*inline-flex/.test(SRC), "通话态才显示");
    ok(r, /\.phone\.talkmode \.topbar h1 \{ display: none/.test(SRC), "通话态标题让位给这颗键");
    /* 纯文字会被老人当标题读、根本不去点 —— 必须是凸起键（有墨边 + 上下高光） */
    ok(r, /\.phone\.talkmode \.joinbtn \{[^}]*box-shadow: inset/.test(SRC), "做成了凸起键（不是一行字）");

    const E = win.YL && win.YL.elf;
    ok(r, !!E && !E.adopted(), "开局是「还没领养」");
    if (!join || !E) return;
    /* 这一条是反证逼出来的（2026-12-05）：上面那几条只查了「点击之后」，
       我却把 elfIn() 里的 adopted() 去掉试了一遍 —— 全绿。
       漏的正是没点之前：DEFAULTS 里 inChat 默认 true（那是给已领养的人
       用的默认值，不是「它已经在这儿」的状态），不判领养，
       按钮一进来就写「小包在听」，而屋里根本没人。
       所以这里单独钉初始文案 —— 只测动作不测初始态，假功能能整个藏过去。 */
    ok(r, (join.textContent || "").replace(/\s/g, "").indexOf("拉入") === 0,
       "没领养：一进来键上就是「拉入」，不是「在听」");

    /* ① 没领养就按：不许改库、不许装成功，要给一扇真门 */
    join.click();
    ok(r, !doc.getElementById("elfask").classList.contains("hide"),
       "没领养：弹出「去请它回来」，不装没看见");
    ok(r, win.localStorage.getItem("ylzs_elf_v1") == null,
       "没领养：一个字都没往库里写（写了就是假装拉进来了）");
    ok(r, /elfadopt\.html/.test(SRC), "「去请它回来」真能走到领养页");
    doc.getElementById("elfno").click();
    ok(r, doc.getElementById("elfask").classList.contains("hide"), "「先这样」能收起来，通话不中断");

    /* ② 领养了、还没拉进来：点一下要真写库、要当面应一声 */
    win.localStorage.setItem("ylzs_elf_v1",
      JSON.stringify({ adoptedAt: Date.now(), nickname: "小包", inChat: false }));
    join.click();
    ok(r, E.read().inChat === true, "点了：inChat 真的写成 true");
    const elfSub = doc.querySelector(".sub.elf");
    ok(r, !!elfSub, "字幕里出现小包那一句（当面应一声，不是只改个开关）");
    ok(r, !!elfSub && !!elfSub.querySelector(".who2"), "小包那句贴了名字（第三个声音要报名）");
    ok(r, !!elfSub && elfSub.textContent.indexOf("小包") === 0, "名字在正文前面，不是混在句子里");
    ok(r, (join.textContent || "").indexOf("在听") >= 0, "键变成「小包在听」");
    ok(r, join.getAttribute("aria-pressed") === "true", "aria-pressed 跟着变（读屏也知道）");
    /* 回对话页不许再自我介绍一遍：这一页已经当面说过了 */
    const tf = SRC.slice(SRC.indexOf("function toggleElf"), SRC.indexOf("var CATNAME"));
    ok(r, !/set(Item)?\(\s*"ylzs_elf_told"/.test(tf), "拉入时不写 told（回对话页不会再自我介绍一次）");

    /* ③ 再点回屋 */
    join.click();
    ok(r, E.read().inChat === false, "再点：回屋，inChat 写回 false");
    ok(r, (join.textContent || "").indexOf("拉入") >= 0, "键变回「拉入小包」");

    /* ④ 名字跟着走：老人给它改名以后，键上不能还写「小包」 */
    win.localStorage.setItem("ylzs_elf_v1",
      JSON.stringify({ adoptedAt: Date.now(), nickname: "豆豆", inChat: true }));
    join.click();                                  // 已拉入 → 回屋，顺带重画
    ok(r, (join.textContent || "").indexOf("豆豆") >= 0,
       "改叫豆豆，键上就是豆豆（不是还写小包）");

    /* ⑤ 后端要知道它这会儿在不在，否则「小包在吗」会答错 */
    ok(r, /ctx\.elf_in/.test(SRC) && /ctx\.elf_talk/.test(SRC),
       "请求里带上 elf_in / elf_talk（后端靠它分三种答法）");

    /* ── ＋ 号与小窗陪同（2026-12-05 用户要求）──────────────────
       三件一起钉，缺一件这功能就是假的：
         ① 顶栏那颗 ▣ 真能开出小窗。入口在 2026-12-10 从「＋」面板搬上来 ——
            这一页不再有键盘和「＋」（见下面通话页底部那组断言），
            但功能不能跟着入口一起消失；
         ② 点之前不出现、点之后真出现；
         ③ 点完当面应一声。
       ② 的**初始态**单独测，不跟动作后态并成一条：只测「点了之后出现」，
       等于默认它一开始就是对的，假功能能整个藏过去（这页刚栽过一次）。 */
    const pip = doc.getElementById("pip");
    const pipTop = doc.getElementById("pipbtn");
    ok(r, !!pipTop, "顶栏有「小窗陪同」这颗键");
    /* 键上不许只放一个 ▣ 之类的记号：老人不认识那个方块，
       按下去之前他不知道会发生什么。写两个字，读得出来。 */
    ok(r, !!pipTop && (pipTop.textContent || "").trim() === "小窗",
       "键上写「小窗」两个字（不是一块看不懂的记号）");
    ok(r, /\.phone #pipbtn \{\s*display:\s*none/.test(SRC), "拨号态不显示");
    ok(r, /\.phone\.talkmode #pipbtn \{[^}]*display:\s*inline-flex/.test(SRC), "通话态才显示");
    ok(r, !!pip && !pip.classList.contains("on"), "浮层在，但没点之前不浮出来（初始态）");
    if (pipTop && pip) {
      pipTop.click();
      ok(r, pip.classList.contains("on"), "点 ▣：浮层真出来");
      ok(r, !!pip.querySelector("#pipface svg"), "浮层里有小包的脸（不是一块空白）");
      const px = doc.getElementById("pipx");
      ok(r, !!px, "浮层有关闭键");
      if (px) {
        px.click();
        ok(r, !pip.classList.contains("on"), "点 × 能收起（他嫌碍事就收）");
      }
    }

    /* ── 小窗信号只认后端给的字段（2026-12-05 晚改）──────────────
       原来这一页自己拿一张答应词表和 social.py 的 _YES 对齐，两张表一字不差
       才对得上；对不上就是「它说开着了、屏幕上没有」。现在后端在
       replies[0].pip 里给 ask / yes / no，前端一条信号一个动作，不判词。
       这里既查接线、也真发一轮看屏幕 —— 只查接线的话，
       `j.replies.join("\n")` 那种「接上了但显示 [object Object]」照样全绿。 */
    const PY = fs.readFileSync("D:/ylzs-v2/v2api/social.py", "utf8");
    const GD = fs.readFileSync("D:/ylzs-v2/v2api/guard.py", "utf8");
    ok(r, /_PIP_WORD\s*=\s*"小窗"/.test(PY), "后端接头词仍是「小窗」（social.py 的 _PIP_WORD）");
    ok(r, /pip="ask"/.test(PY) && /pip="yes"/.test(PY) && /pip="no"/.test(PY),
       "三条规则各自带 pip 信号（ask / yes / no）");
    ok(r, /r0\["pip"\]\s*=\s*"ask"/.test(PY), "出口补问那句也置 pip=ask（不然他答「要」时没人接得住）");
    ok(r, /rep\["pip"\]\s*=\s*hit\["pip"\]/.test(GD), "guard 把 pip 递进 replies[0]");
    ok(r, /pipSignal\(r0\)/.test(SRC), "前端收的是 replies[0] 那个对象，不是拼好的字符串");
    ok(r, !/j\.replies\.join/.test(SRC), "不再对 replies 调 join（对象数组 join 出来是 [object Object]）");
    ok(r, /r0\.final_text/.test(SRC), "取字照 app.js 的做法：replies[0].final_text");
    ok(r, !/PIP_YES/.test(SRC) && !/pipCheck/.test(SRC),
       "前端不再自己存答应词表（判据只有后端一处）");

    /* 真发一轮：后端说「这就开」并给 pip=yes。屏幕上必须出现这句话，
       浮层要自己开 —— 这是**行为**，接线对了但显示错，只有跑一轮才看得见。 */
    win.fetch = mockFetch({
      "/api/v2/chat": {
        replies: [{
          final_text: "好，这就开。您看屏幕右下角。",
          speak_text: "好，这就开。您看屏幕右下角。",
          pip: "yes",
        }],
        /* 小包那句（2026-12-05 晚加）。这一页原来只取 replies[0]，
           `elf_say` 整个丢了 —— 老人刚把它拉进通话页，它想说一句，
           屏幕上没有、耳朵里也没有，而别的页面两句都出。 */
        elf_say: "我在这儿陪着您，不着急。",
      },
    });
    const comp = doc.querySelector("#composer .composer") || doc.getElementById("composer");
    const api = comp && comp.__api;
    const vbtn = doc.querySelector("#composer .vbtn");
    /* 通话页不再有键盘输入（2026-12-10 用户要求），
       但「说了话 → 后端回 → 字幕落地」这条链必须照旧验，
       所以走组件自己的 sendText（语音转写出结果时走的就是它）。 */
    ok(r, !doc.querySelector("#composer input"), "通话页没有键盘输入框");
    ok(r, !!vbtn, "有那颗大话筒键");
    ok(r, !!api && typeof api.sendText === "function", "组件能直接发一句话（语音识别用它）");
    if (api && typeof api.sendText === "function") {
      api.sendText("要");
      await wait(150);
      const subs = [...doc.querySelectorAll("#subs .sub.ai")];
      const lastTxt = subs.length ? (subs[subs.length - 1].textContent || "") : "";
      ok(r, lastTxt.indexOf("[object Object]") < 0,
         "字幕里没有 [object Object]（后端 replies 是对象数组）");
      ok(r, lastTxt.indexOf("好，这就开") >= 0, "字幕显示的是 replies[0].final_text 那句");
      ok(r, !!pip && pip.classList.contains("on"), "后端给 pip=yes：浮层自己开（不用他再点一次）");

      /* 小包那句必须落地（2026-12-05 晚）。
         判据放两条：屏幕上有没有、念的时候是不是串着念的。
         只断言「elf_say 出现在 SRC 里」等于没测 —— 那行注释也能让它绿。

         注意别取「第一条 .sub.elf」：拉入时已经有一条「我在听着呢」，
         取第一条永远拿到那句，新加的这句在哪都看不见（这条第一次就踩了）。
         改成取**最后一条**，并且全页搜正文。 */
      const allSubs = [...doc.querySelectorAll("#subs .sub")];
      const lastSub = allSubs.length ? allSubs[allSubs.length - 1] : null;
      const pageTxt = (doc.getElementById("subs").textContent || "");
      ok(r, pageTxt.indexOf("我在这儿陪着您，不着急。") >= 0,
         "后端给了 elf_say：字幕里真出现小包那一句");
      ok(r, !!lastSub && lastSub.className.indexOf("elf") >= 0,
         "最后一条是小包的气泡（不是混进小智那一路）",
         lastSub ? lastSub.className : "无");
      /* 两句要串着念，不能各调一次 speak —— 后一次会把前一次 stop 掉，
         屏幕上两句都写着、耳朵里只响后一句。 */
      ok(r, /YL\.speakAll\(\[\s*rep\s*,\s*elf\s*\]/.test(SRC),
         "小智和小包串着念（speakAll([小智, 小包])，不互相掐）");
    }
  });

  /* ── 出声：切句与串着念（2026-12-05 晚，拍板②）────────────────
     用户拍板「流式出声要」。先量过：后端一轮 0.9 毫秒（p50），
     所以瓶颈根本不在「等生成」—— 真等待在**远端合成**那一侧：
     它要整段合成完才返回一个 mp3，话越长等越久。
     于是落地做两件，各有各的判据：
       ① splitSay 把话切成几口（切错就吞字，所以第一条断言是拼回去等于原文）；
       ② speakAll 让两句串着念（各调一次 speak 的话，后一句会掐掉前一句）。 */
  await run("phone.html?talk=1", async (doc, win, r) => {
    const SP = win.YL && win.YL.splitSay;
    ok(r, typeof SP === "function", "YL.splitSay 露出来了（断言能直接调它）");
    if (typeof SP !== "function") return;

    /* 最要紧的一条：切完拼回去必须一字不差。切的目的是分段出声，
       不是改写 —— 吞掉一个逗号听不出来，吞掉半句他会以为漏听了。 */
    const CASES = [
      "哎，惦记一个人的时候，屋里更静。您这一天是怎么过的？",
      "我闺女有半个月没来了，心里空落落的。",
      "好。",
      "行，您慢慢来，不着急，我在这儿等着您呢，哪儿也不去，您把手里那件事弄完再说。",
      "嗯",
    ];
    let lost = [];
    for (const c of CASES) {
      const got = SP(c).join("");
      if (got !== c.replace(/\s+/g, "")) lost.push(c + " → " + got);
    }
    ok(r, !lost.length, "切完拼回去一字不差（5 句真话）", lost.join("；"));

    const two = SP("哎，惦记一个人的时候，屋里更静。您这一天是怎么过的？");
    ok(r, two.length === 2, "一句 25 字的话切成 2 口（不是整段硬合成）", two.length);
    ok(r, two.length === 2 && /[。！？]$/.test(two[0]),
       "第一口停在句号上（不是从词中间断开）", two[0]);
    ok(r, two.length > 1 && two[two.length - 1].length >= 1,
       "最后一口不是空的（空段会让 onended 提前触发一次）");

    const one = SP("好。");
    ok(r, one.length === 1 && one[0] === "好。",
       "短句不切（「好。」单念一声像打断，不像说话）", one);
    ok(r, SP("").length === 0, "空串切出 0 段（不是 [\"\"]）");
    ok(r, SP(null).length === 0, "null 不抛异常");
    const noPunc = "我今天上午去菜市场转了转";
    ok(r, SP(noPunc).length === 1, "没标点的一口气话不硬切（硬切会切在词中间）", SP(noPunc));
    const long = SP("行，您慢慢来，不着急，我在这儿等着您呢，哪儿也不去，您把手里那件事弄完再说。");
    ok(r, long.length >= 3, "60 字的长句切成 3 口以上（长句是老人最容易听丢的）", long.length);
    ok(r, long.every((x) => x.length <= 30),
       "每一口都不超过 30 字（超过就又是一句听不完的长句）",
       long.map((x) => x.length).join("/"));

    /* speakAll：空表要当场收尾，两段要真的排着队 */
    ok(r, typeof win.YL.speakAll === "function", "YL.speakAll 露出来了");
    if (typeof win.YL.speakAll !== "function") return;
    let ended = 0;
    const r1 = win.YL.speakAll([], { onend: () => { ended++; } });
    ok(r, r1 === false && ended === 1,
       "空表：返回 false 并立刻收尾（否则调用方永远等不到 onend）", [r1, ended]);
    ended = 0;
    const r2 = win.YL.speakAll(["甲。", "乙。"], { onend: () => { ended++; } });
    ok(r, r2 === true && ended === 0,
       "两段：返回 true，且不立刻收尾（说明第二段是排队，不是同时念）", [r2, ended]);
    win.YL.speakStop();
  });

  /* ── 通话态要有出口（2026-12-05 两人实测）──────────────────
     一位老人原话：「挂机键，正在通话中突然按错了挂机，可能得罪人」。
     查下来这一页从头到尾**没有**结束的地方，只能按左上角「返回」，
     而「返回」在他心里是「退出去」，按下去更慌。
     这里守三件：键在、写的是「结束通话」、按了回小智页；外加两件别退步的：
     不许叫「挂断」（他不挂谁的电话）、不许用红色（红色＝警告）。
     文案在 2026-12-10 从「说完了」改过来 —— 用户真机原话：
     「指代不够清楚，老人会误以为自己发言完毕是点这个才能得到回复」。 */
  await run("phone.html?talk=1", async (doc, win, r) => {
    const SRC = fs.readFileSync(path.join(ROOT, "phone.html"), "utf8");
    const d = doc.getElementById("done");
    ok(r, !!d, "通话态有出口这颗键");
    if (!d) return;
    ok(r, (d.textContent || "").trim() === "结束通话", "键上写的是「结束通话」");
    ok(r, (d.textContent || "").indexOf("挂断") < 0, "不叫「挂断」（这不是挂谁的电话）");
    /* jsdom 不做布局，offsetParent / getClientRects 永远是空 —— 拿它判「看得见」
       只会得到一条永远红的断言（这条第一次就踩了）。改成查样式表里那两条：
       默认 display:none，通话态 display:block。 */
    ok(r, /\.phone #done \{\s*display:\s*none/.test(SRC), "平时不显示");
    ok(r, /\.phone\.talkmode #done \{[^}]*display:\s*block/.test(SRC), "通话态才显示");
    ok(r, !doc.getElementById("pad") || doc.getElementById("pad").classList.contains("hide"),
       "通话态里没有拨号盘（进去就该是说话，不是按号）");

    /* 点了要回小智页。jsdom 不做真跳转，所以查源码里那一句 ——
       查文案不查行为会假绿，但这里只有一行导航，钉住它就够。 */
    ok(r, /location\.href\s*=\s*"chat\.html"/.test(SRC), "按了回小智页");
    ok(r, /speakStop/.test(SRC.slice(SRC.indexOf('$("done")'))), "按之前先停播报（不然人走了声音还在念）");
    /* 颜色：不许出现红色系。老人把红键读成「会出事」。
       查「说完了」那段样式里有没有红。 */
    const i = SRC.indexOf("#done {");
    const css = i > 0 ? SRC.slice(i, i + 420) : "";
    ok(r, css.length > 0 && !/#(d|e|f)[0-9a-f]{2}[0-9a-f]{3}/i.test(css), "「说完了」不用红色");
  });

  /* ── 小精灵页：防骗课堂 ───────────────────────────────── */
  await run("elf.html", async (doc, win, r) => {
    ok(r, !!doc.getElementById("anti"), "有防骗小课堂");
    // 2026-11-22 改版：四行卡压成一条 48 高的横条，正文收进抽屉。
    // 原来断言的是「一进页面 ontitl 就有 50 字」——那是旧结构，
    // 现在默认必须收起，点「听」才展开，这两条都要查。
    const bar = doc.getElementById("anow");
    ok(r, bar && bar.textContent.length > 6, "横条上有字：" + (bar ? bar.textContent.slice(0, 14) : "无"));
    ok(r, doc.getElementById("antiFull").hidden, "正文默认收起（不占老人的屏）");

    doc.getElementById("antiOpen").click();
    ok(r, !doc.getElementById("antiFull").hidden, "点「听」能展开");

    const t0 = doc.getElementById("antititle").textContent;
    ok(r, t0.length > 3, "条目标题：" + t0.slice(0, 12) + "…");
    ok(r, doc.getElementById("antibody").textContent.length > 10, "展开说明不是空的");

    const nextBtn = [...doc.getElementById("antiRow").querySelectorAll("button")]
      .find((b) => b.textContent === "下一条");
    ok(r, !!nextBtn, "有「下一条」");
    if (nextBtn) {
      nextBtn.click();
      ok(r, doc.getElementById("antititle").textContent !== t0, "「下一条」能翻");
    }
    ok(r, Array.isArray(win.YL.ANTI_TIPS) && win.YL.ANTI_TIPS.length >= 6,
       "防骗条目 = " + (win.YL.ANTI_TIPS || []).length + " 条");

    /* 2026-11-23：防骗内容改成「每天从官方站取」。
       这一段验的是**取不到**时的表现 —— 必须说「本地整理」，不能装成官网今天的。 */
    ok(r, bar.textContent.indexOf("本地整理") >= 0,
       "取不到官网时写「本地整理」：" + bar.textContent.slice(0, 18));
    const btns2 = [...doc.getElementById("antiRow").querySelectorAll("button")]
      .map((b) => b.textContent);
    ok(r, btns2.indexOf("看原文") < 0, "本地条目没有「看原文」（点了没地方去的按钮不许挂）");
    ok(r, btns2.indexOf("念给我听") >= 0, "有「念给我听」");

    // 陪伴日历那条断言随着 2026-11-22 改版一起撤了：日历挪进 elfcheck.html，
    // 房间页不再摊一张月历。旧断言查 #calGrid，在房间页已经不存在。
  });

  /* ── 小精灵页：防骗内容「从官网取到了」那条路 ─────────────
     接口回一条真内容（带官方原网址）。这时必须：
     ① 横条写「官网今天这条」；② 展开后有「看原文」；③ 标题是接口给的。 */
  const ANTI_ONE = {
    ok: true,
    day: "2026-11-23",
    at: "2026-11-23 06:30",
    stale: false,
    items: [{
      title: "养老保险缴够15年就能坐等退休？回应来了",
      url: "https://www.piyao.org.cn/20261118/9f38d91bf69443f786506a758273b44c/c.html",
      src: "中国互联网联合辟谣平台",
      org: "中央网信办违法和不良信息举报中心主办",
      date: "2026-11-18",
    }],
  };
  await run("elf.html", async (doc, win, r) => {
    await wait(60);
    const bar = doc.getElementById("anow");
    ok(r, bar.textContent.indexOf("官网") >= 0, "横条写「官网今天这条」：" + bar.textContent.slice(0, 20));
    doc.getElementById("antiOpen").click();
    ok(r, doc.getElementById("antititle").textContent === ANTI_ONE.items[0].title,
       "标题用的是接口给的那条");
    const btns = [...doc.getElementById("antiRow").querySelectorAll("button")]
      .map((b) => b.textContent);
    ok(r, btns.indexOf("看原文") >= 0, "官方条目有「看原文」");
    ok(r, !!(win.YL.req), "页面通过 YL.req 取数（同源，不被跨域拦）");
  }, mockFetch({ "/api/v2/anti": ANTI_ONE }));

  /* ── 读官方原文：正文用我们的大字重排 ───────────────────
     这一页是「点进去真能看见」的最后一环。官网是 14px 电脑版排版，
     老人两只手放大才看得清，所以正文由后端抓回、我们排。
     这里验：标题、段落数、出处三样都在。 */
  await run("read.html?u=https%3A%2F%2Fwww.piyao.org.cn%2F20261118%2F9f38d91bf69443f786506a758273b44c%2Fc.html",
    async (doc, win, r) => {
      await wait(60);
      const t = doc.querySelector("h2.atitle");
      ok(r, !!t && t.textContent.length > 5, "标题渲染出来了：" + (t ? t.textContent.slice(0, 14) : "无"));
      const ps = doc.querySelectorAll(".body p");
      ok(r, ps.length >= 2, "正文段落 = " + ps.length + " 段");
      ok(r, doc.getElementById("src").textContent.indexOf("辟谣") >= 0, "出处写着是哪一家");
      ok(r, !!doc.getElementById("goOff2"), "底部留了「看官方原网页」");
      /* 「来源」这行的显隐（2026-12-14）：
         `.srcline{display:flex}` 会压过 `[hidden]`，所以「藏」到底生不生效，
         要看浏览器算出来的值，不能只看属性。
         取到内容时它本来就该露出来（写清哪一家、什么时候取的）—— 这里验露出。 */
      const sc = doc.getElementById("srcline");
      ok(r, !sc.hidden && win.getComputedStyle(sc).display !== "none"
             && doc.getElementById("src").textContent.length > 4,
         "取到内容后，「来源」那行露出来并写清了出处");
    },
    mockFetch({
      "/api/v2/read": {
        ok: true,
        title: "养老保险缴够15年就能坐等退休？回应来了",
        paras: ["第一段测试正文。", "第二段测试正文。"],
        url: "https://www.piyao.org.cn/20261118/9f38d91bf69443f786506a758273b44c/c.html",
        src: "中国互联网联合辟谣平台",
        org: "中央网信办违法和不良信息举报中心主办",
        at: "2026-11-23 06:31",
      },
    }));

  /* 取不到的时候，「来源」那行必须真的收起来（2026-12-14）。
     原来 `.srcline{display:flex}` 把 `[hidden]` 顶掉了，于是这一屏会留下
     一颗空荡荡的「官方原文」标 —— 正文说着没取下来，上头却像有出处。 */
  await run("read.html?u=https%3A%2F%2Fwww.piyao.org.cn%2F20261118%2Fx.html",
    async (doc, win, r) => {
      await wait(120);
      const sc = doc.getElementById("srcline");
      ok(r, sc.hidden && win.getComputedStyle(sc).display === "none",
         "取不到内容时，「来源」那行是真的收起来的（不是留一条空壳）");
      ok(r, !!doc.querySelector(".fail"), "并且明说这一篇没取下来");
    });

  /* ── 常识手册页（2026-11-24「偏方要有官方的正规解法」那一批）───────
     验三件在这页上必须成立的事：
       ① 每条都带「依据」和「看官网」—— 缺一条就是没出处的断言，用户明令不许
       ② 依据按钮跳的是 browse.html 的外链模式，不是直接 location.href 跳走
       ③ 取不到接口时明说取不到，不塞一份假内容进来 */
  await run("help.html", async (doc, win, r) => {
    await wait(80);
    const facts = doc.querySelectorAll(".fact");
    ok(r, facts.length === 3, "三条知识都渲染出来了（" + facts.length + "）");
    ok(r, doc.querySelectorAll(".cathead").length === 3, "分类标题 = 3");
    ok(r, !!doc.getElementById("cat-firstaid"), "分类有锚点，导航能跳");
    /* 带孩子那一类（2026-11-24 晚加）。老人一天大半时间在带孙子，
       手册里原来一条都没有 —— 这一块必须能翻到。 */
    ok(r, !!doc.getElementById("cat-kidsafe"), "有「带孩子」分类的锚点");
    const one = facts[0];
    ok(r, !!one && one.querySelector(".fsrc .row"), "每条底下都有「依据」行");
    const a = one && one.querySelector(".fsrc a");
    ok(r, !!a && a.getAttribute("href").indexOf("browse.html?url=") === 0,
       "依据按钮走 browse 外链，不当场跳走");
    ok(r, !!a && a.getAttribute("href").indexOf("official=1") > 0, "标了 official=1（地址栏走官网样）");
    const steps = one ? one.querySelectorAll(".fstep").length : 0;
    ok(r, steps >= 2, "该这么办写了 " + steps + " 步");
    ok(r, doc.getElementById("hot").children.length === 2, "官方电话列出来了（" + doc.getElementById("hot").children.length + " 个）");
    ok(r, doc.getElementById("hotcard").hidden === false, "电话卡不是藏着的");
  }, mockFetch({
    "/api/v2/facts": {
      ok: true, n: 3,
      cats: [
        { cat: "firstaid", title: "急救与生活误区", items: [
          { k: "burn", myth: "烫伤抹牙膏", wrong: "热气散不出。",
            right: ["凉水冲十五分钟", "盖干净布去医院"], more: "", call: "",
            why: "", org: "中国疾病预防控制中心 · 健康科普",
            url: "https://www.chinacdc.cn/jkkp/" },
        ]},
        { cat: "law", title: "打工维权", items: [
          { k: "wage_owe", myth: "老板欠工资", wrong: "堵门没用。",
            right: ["打 12333", "去劳动监察投诉"], more: "", call: "",
            why: "《保障农民工工资支付条例》", org: "人力资源和社会保障部",
            url: "https://www.mohrss.gov.cn/SYrlzyhshbzb/" },
        ]},
        { cat: "kidsafe", title: "带孩子 · 磕着烫着怎么办", items: [
          { k: "kid_scald", myth: "孩子烫着了，先冲水", wrong: "",
            right: ["凉水冲 15 到 20 分钟", "别抹牙膏酱油"], more: "",
            call: "烫的地方比孩子手掌大就去医院",
            why: "", org: "国家卫生健康委 · 3 岁以下婴幼儿健康养育照护指南（试行）",
            url: "https://www.gov.cn/zhengce/zhengceku/2022-11/29/5729421/files/615b32f8e48d42e7ad26f4c7dd2c79f5.doc" },
        ]},
      ],
      hotlines: [{ n: "120", what: "急救" }, { n: "12348", what: "法律咨询" }],
    },
  }));

  /* 取不到接口时：要说实话，不能空着也不能编 */
  await run("help.html", async (doc, win, r) => {
    await wait(80);
    const empty = doc.querySelector("#body .empty");
    ok(r, !!empty && empty.textContent.indexOf("联网") >= 0,
       "接口取不到时明说要联网：" + (empty ? empty.textContent.slice(0, 12) : "无"));
    ok(r, doc.querySelectorAll(".fact").length === 0, "没塞假条目进来");
  });

  /* ── 气泡里的依据块 + 加粗渲染 ─────────────────────────────
     这两样是常识库在页面上的落点，坏了不会报错，只会静悄悄少一块。 */
  await run("chat.html", async (doc, win, r) => {
    await wait(60);
    ok(r, typeof win.YL.srcBlock === "function", "依据块函数在");
    const box = win.YL.srcBlock({
      org: "中国疾病预防控制中心 · 健康科普",
      url: "https://www.chinacdc.cn/jkkp/",
      why: "《工伤保险条例》第十七条",
      org2: "中国红十字会",
    });
    ok(r, !!box && box.querySelector(".srcrow"), "依据块画出了行");
    ok(r, box && box.textContent.indexOf("中国疾病预防控制中心") >= 0, "写清了是哪家单位");
    ok(r, box && box.textContent.indexOf("《工伤保险条例》第十七条") >= 0, "带上了法规名");
    const links = box ? box.querySelectorAll("a.srcgo") : [];
    ok(r, links.length === 1, "只给一颗「看官网」按钮（" + links.length + "）");
    ok(r, links.length === 1 && links[0].getAttribute("href").indexOf("browse.html?url=") === 0,
       "按钮走 browse 外链");
    ok(r, box && box.textContent.indexOf("中国红十字会") >= 0, "第二条依据写出来了");
    // 没有网址就不许出现按钮 —— 点了没地方去的按钮比没有更糟
    const noUrl = win.YL.srcBlock({ org: "某某单位", url: "" });
    ok(r, noUrl && noUrl.querySelectorAll("a").length === 0, "没网址时不画按钮");

    // 加粗：** ** 要变成 .b，且不能把转义、数字加粗搞坏
    const tb = win.YL.textBold;
    ok(r, typeof tb === "function", "加粗函数在");
    const h1 = tb("**出不了声**就拍他背");
    ok(r, h1.indexOf('<span class="b">出不了声</span>') >= 0, "** ** 渲染成加粗");
    ok(r, h1.indexOf("**") < 0, "没有漏掉的星号");
    const h2 = tb("打 120，别等");
    // 数字加粗是原样保留的老行为：正则把紧跟的标点也裹进去了（「120，」一起变重点色），
    // 视觉上没差别，所以断言只查「包住了」和「没丢失」，不查精确边界。
    ok(r, h2.indexOf('class="num"') >= 0 && h2.indexOf("120") >= 0, "数字还是加粗的");
    const h3 = tb("<script>x</script>");
    ok(r, h3.indexOf("&lt;script&gt;") === 0, "尖括号仍然被转义");
  });

  /* ── 外链模式：官网卡片点进去之后的页面 ─────────────────
     地址由后端白名单给，这条链路必须做到「哪一家、哪个域名」写在脸上，
     并且嵌不进去时有降级按钮。 */
  await run("browse.html?url=https%3A%2F%2Fwww.301hospital.com.cn%2F&name=%E8%A7%A3%E6%94%BE%E5%86%9B%E6%80%BB%E5%8C%BB%E9%99%A2&official=1&source=%E5%9B%BD%E5%AE%B6%E5%8D%AB%E5%81%A5%E5%A7%94", async (doc, win, r) => {
    const ext = doc.getElementById("external");
    ok(r, ext && !ext.classList.contains("hide"), "外链模式显示出来了");
    ok(r, doc.querySelector("main.page").classList.contains("hide"), "步骤区已隐藏");
    ok(r, doc.getElementById("sitename").textContent.indexOf("解放军总医院") >= 0, "标题写的是哪一家");
    ok(r, doc.getElementById("url").textContent.indexOf("301hospital.com.cn") >= 0, "地址栏显示的是它自己的域名");
    ok(r, doc.getElementById("badge").textContent === "官网", "标了「官网」");
    ok(r, !!doc.querySelector(".pet.hide"), "外链模式把桌宠收起来（别挡着官网）");
    ok(r, (doc.getElementById("frame").getAttribute("src") || "").indexOf("301hospital.com.cn") >= 0, "iframe 指向白名单地址");
    ok(r, doc.getElementById("srcline").textContent.indexOf("卫健委") >= 0, "注明了网址出处");
    ok(r, !!doc.getElementById("openOut"), "有「用浏览器打开」的降级按钮");
    ok(r, doc.getElementById("fbmask").classList.contains("hide"), "默认不显示降级卡");
  });

  await run("browse.html?k=pay&pet=1", async (doc, win, r) => {
    /* 2026-12-10 用户真机意见：四步列表一屏摊开，老人「根本看不明白流程」。
       改成一屏只显一步，进度写成「第 1 步，共 4 步」；
       顺序和内容一步没少，只是不在同一屏里堆着。 */
    ok(r, doc.querySelectorAll("#steps .step").length === 1, "一屏只显示一步（不是四步摊开）");
    ok(r, /第 1 步，共 4 步/.test((doc.getElementById("prog") || {}).textContent || ""), "进度 = 第 1 步，共 4 步");
    ok(r, /您自己点/.test(doc.body.textContent), "页面上说清「您自己点，我陪着」");
    ok(r, !!doc.getElementById("pet") && !doc.getElementById("pet").classList.contains("min"), "陪伴模式桌宠在场");
    ok(r, doc.getElementById("url").textContent.indexOf("95598") >= 0, "地址栏写的是官方域名");
    doc.getElementById("next").click();
    ok(r, /第 2 步，共 4 步/.test((doc.getElementById("prog") || {}).textContent || ""), "点下一步进到第 2 步");
    ok(r, doc.querySelectorAll("#steps .step").length === 1, "翻页后仍然只有一步");
  });

  /* 2026-12-11 加了「坐公交」。这一组守的是那一处最容易犯的错：
     k=bus 不在本地占位表里，页面若拿「交电费」那四步顶上，
     老人打开「坐公交」会看见「微信里搜网上国网」，然后真去搜。 */
  await run("browse.html?k=bus&pet=1", async (doc, win, r) => {
    await wait(80);
    /* 只查**看得见的**那两块：网址栏和步骤区。
       不要用 body.textContent —— 它把 <script> 里的注释也算了进去，
       注释里写着「原来这里写的是网上国网」，一查就假红（2026-12-11 踩到）。 */
    const vis = (doc.getElementById("url").textContent || "") + " " +
                (doc.getElementById("steps").textContent || "");
    ok(r, vis.indexOf("网上国网") < 0 && vis.indexOf("95598") < 0,
       "公交页正文里不许出现交费的官网（不拿电费那套冒充）");
    ok(r, /高德地图|车来了/.test(doc.getElementById("url").textContent || ""),
       "公交页网址栏写的是公交软件的官网");
    ok(r, doc.querySelectorAll("#steps .step").length === 1, "公交页一屏一步");
    ok(r, /第 1 步，共 5 步/.test((doc.getElementById("prog") || {}).textContent || ""),
       "公交是五步（步骤由后端给，不是本地占位）");
    ok(r, /公交|几路/.test(vis), "公交页上确实写的是坐车这件事");
  }, mockFetch({
    "/api/v2/service/plan": {
      ok: true, task: "bus", name: "坐公交", app: "",
      steps: [
        { b: "打开能看公交的软件", s: "高德地图、百度地图，或者专看公交的「车来了」", say: "先把能看公交的软件打开。", secret: false },
        { b: "说清从哪儿到哪儿", s: "顶上搜索框打线路号，或者打起点终点", say: "打几路，或者从哪儿到哪儿。", secret: false },
        { b: "看「还有几站」那一行", s: "点开线路，每站后面写着还有几站", say: "看还有几站。", secret: false },
        { b: "看首末班时间", s: "线路详情里有「首末班」", say: "看首末班。", secret: false },
        { b: "上车刷卡或者投币", s: "老年卡、公交卡都能刷", say: "上车刷卡。", secret: false },
      ],
    },
  }));

  /* ── 其余三页没被改坏 ─────────────────────────────────── */
  await run("community.html", async (doc, win, r) => {
    ok(r, !doc.querySelector(".sections"), "三栏并排已删除");
    ok(r, !!doc.querySelector(".fabplus"), "社区页加号圆键仍在");
    ok(r, !!doc.getElementById("regionBtn"), "左上角有范围键");

    /* 演示帖全部删除（2026-12-10 用户要求），所以这一页在没网时必须是空态。
       「没网」和「真的没有帖子」要分开说：前者是线断了，后者是社区还空着。 */
    await wait(80);
    const listTxt = (doc.getElementById("list") || doc.body).textContent || "";
    ok(r, /连不上/.test(listTxt), "没网时说「连不上」，不装成空");

    // 发帖入口（2026-12-10 重做）：＋ 不再弹「说一句就发」的小层，改成整页编辑。
    // 旧弹层只能当场说一句话、发不了图、没有标题和预览，用户真机否掉了
    // （原话：「＋号菜单点不动，老人无法发送图片呀」）。
    // 这里守两件事：旧弹层真的删干净了（反证）、＋ 指向新的编辑页。
    const communitySrc = fs.readFileSync(path.join(ROOT, "community.html"), "utf8");
    ok(r, !doc.getElementById("sheetNew"), "旧「说一句就发」弹层已删（反证）");
    ok(r, !doc.getElementById("kinds"), "旧四类选择器已删（反证）");
    ok(r, /post-new\.html/.test(communitySrc), "＋ 指向整页编辑 post-new.html");
    /* 回社区这一下也要查审核结果（2026-12-10）：
       老人发完帖第一件事是回社区看，通过的消息就该在这儿碰见他，
       而不是非得再进一趟「我的」才知道。 */
    ok(r, /reviewWatch|ylzs_seen_review/.test(communitySrc) || /reviewWatch/.test(APP),
       "回社区时也会查一次审核结果");
  });

  /* ── 发帖时间的四档说法（2026-12-13）──────────────────────────
     用户原话逐档给过：「1 分钟内的写刚刚，1~60 分钟的写具体分钟前，
     1~24 小时的写具体小时前，如 12 小时 25 分钟前，就写 12 小时前，
     1 天后的写具体日期，如 11 月 10 日 11 点 19 分发出，就写 11 月 10 日 11 点 19 分」。
     为什么必须重做：后端给的 hours 是四舍五入到一位小数的**小时数**
     （界面上真出现过「1.1 小时前」「22.4 小时前」），一小时以内全是 0，
     永远算不出「几分钟前」；而且社区和详情原来各写一份，说法还不一样。
     现在只有 YL.when 一处 —— 钉它，不钉某一页的渲染。 */
  await run("community.html", async (doc, win, r) => {
    const w = win.YL && win.YL.when;
    ok(r, typeof w === "function", "时间说法只有一处（YL.when），不是每页各写一份");
    if (typeof w !== "function") return;
    const p2 = (n) => (n < 10 ? "0" + n : "" + n);
    /* 构造「N 秒前」的本地时刻串。不能用 toISOString()：那是 UTC，
       而 YL.when 把 created_at 当本地时间解析，差 8 小时会把「刚刚」算成「8小时前」。 */
    const ago = (sec) => {
      const t = new Date(Date.now() - sec * 1000);
      return t.getFullYear() + "-" + p2(t.getMonth() + 1) + "-" + p2(t.getDate())
        + "T" + p2(t.getHours()) + ":" + p2(t.getMinutes()) + ":" + p2(t.getSeconds());
    };
    ok(r, w(ago(30)) === "刚刚", "半分钟前说「刚刚」（实「" + w(ago(30)) + "」）");
    ok(r, w(ago(59)) === "刚刚", "59 秒也说「刚刚」（实「" + w(ago(59)) + "」）");
    ok(r, w(ago(60)) === "1分钟前", "满 1 分钟说「1分钟前」（实「" + w(ago(60)) + "」）");
    ok(r, w(ago(20 * 60)) === "20分钟前", "20 分钟说「20分钟前」（实「" + w(ago(20 * 60)) + "」）");
    ok(r, w(ago(59 * 60 + 30)) === "59分钟前",
       "59 分半仍说「59分钟前」（实「" + w(ago(59 * 60 + 30)) + "」）");
    ok(r, w(ago(3600)) === "1小时前", "满 1 小时说「1小时前」（实「" + w(ago(3600)) + "」）");
    ok(r, w(ago(12 * 3600 + 25 * 60)) === "12小时前",
       "12 小时 25 分说「12小时前」（用户原话，实「" + w(ago(12 * 3600 + 25 * 60)) + "」）");
    ok(r, w(ago(22 * 3600 + 24 * 60)) === "22小时前",
       "22.4 小时不再冒出小数（实「" + w(ago(22 * 3600 + 24 * 60)) + "」）");
    ok(r, w(ago(86399)) === "23小时前",
       "差 1 秒满一天仍说「23小时前」（实「" + w(ago(86399)) + "」）");
    ok(r, w("2026-11-10T11:19:00") === "11月10日11点19分",
       "满 1 天报具体时刻「11月10日11点19分」（实「" + w("2026-11-10T11:19:00") + "」）");
    ok(r, w("", null) === "刚发出去", "既没时刻也没小时数时说「刚发出去」");
    ok(r, w(undefined, 3) === "3小时前", "只剩小时数的老数据按小时说（实「" + w(undefined, 3) + "」）");
    const comSrc = fs.readFileSync(path.join(ROOT, "community.html"), "utf8");
    const postSrc = fs.readFileSync(path.join(ROOT, "post.html"), "utf8");
    ok(r, /YL\.when\(/.test(comSrc) && /YL\.when\(/.test(postSrc),
       "社区列表和详情页都走这一处（各写一份就是同一张卡两种说法）");
    ok(r, !/function timeText/.test(comSrc) && !/function rel\(/.test(postSrc),
       "两页原来各自的 timeText / rel 已删（反证：留着就还有第二套判据）");
  });

  /* 连上了、但社区一条帖子都没有（2026-12-10 演示从零开始，这一段一定会出现）。
     空态不能写「暂无内容」，也不能只说「没有」—— 老人会以为是自己不会用。
     要给一件他能立刻做的事。 */
  await run("community.html", async (doc, win, r) => {
    await wait(120);
    const t = (doc.getElementById("list") || doc.body).textContent || "";
    ok(r, t.indexOf("还没有帖子") >= 0, "库是空的时候说「还没有帖子」");
    ok(r, /发一条|＋/.test(t), "并告诉他怎么发（「您发一条就是头一条」）");
    ok(r, t.indexOf("连不上") < 0, "这时候不许说「连不上」（是真空，不是断线）");
    /* 2026-12-15：公告栏默认藏，后端没发公告就整条不出现。
       原来静态里写死一条「社区医院周四上午义诊」，取数前会先闪出来，
       而且后端没公告时旧逻辑不清空它，会一直挂在页面上。 */
    const nb = doc.getElementById("noticebar");
    ok(r, !!nb && nb.hidden === true && win.getComputedStyle(nb).display === "none",
       "没有公告时，公告栏整条藏起来（算出来的 display 是 none）");
    ok(r, (doc.getElementById("noticeText").textContent || "").trim() === "",
       "公告文字不留示例（是空的）");
  }, mockFetch({ "/api/v2/feed": { notice: "", hot: [], pending: [], latest: [] } }));
  await run("community.html", async (doc, win, r) => {
    await wait(120);
    const nb = doc.getElementById("noticebar");
    ok(r, !!nb && nb.hidden === false && win.getComputedStyle(nb).display !== "none",
       "后端真发了公告，公告栏才出现");
    ok(r, doc.getElementById("noticeText").textContent === "周五下午停水两小时",
       "显示的是后端发的那条公告");
  }, mockFetch({ "/api/v2/feed": { notice: "周五下午停水两小时", hot: [], pending: [], latest: [] } }));

  /* ── 写帖子：编辑页 + 预览页（2026-12-10 新增）──────────────
     用户给的规格逐条钉在这里：三个占位/标题文案、两态切换、
     「下滑浏览后续内容」、返回要问存不存、图片上限 20。 */
  await run("post-new.html", async (doc, win, r) => {
    const ed = doc.getElementById("ed");
    const pv = doc.getElementById("pv");
    ok(r, !!ed && !!pv, "编辑态与预览态都在同一页");
    ok(r, !ed.hidden && pv.hidden, "默认停在编辑态");
    ok(r, doc.querySelector("#ed .topbar h1").textContent.trim() === "写帖子", "编辑页标题 = 写帖子");
    ok(r, doc.querySelector("#pv .topbar h1").textContent.trim() === "预览帖子", "预览页标题 = 预览帖子");
    ok(r, doc.getElementById("ttl").getAttribute("placeholder") === "写个标题吧", "标题占位 = 写个标题吧");
    ok(r, doc.getElementById("ctt").getAttribute("placeholder") === "于此输入帖子内容", "正文占位 = 于此输入帖子内容");
    ok(r, !!doc.getElementById("edVoice"), "顶栏右侧有语音输入键");
    ok(r, doc.getElementById("edVoice").getAttribute("aria-pressed") === "false", "语音默认关着");

    /* 2026-12-12 用户原话：「选标签」「放进圈子」都删，标签太少、放着累赘。
       这三条盯住删干净没有 —— 删了 HTML 但脚本还在抓元素，
       会在控制台里抛 null 的错，页面看着正常、其实每次进来都报一次。 */
    ok(r, doc.getElementById("tagWrap") === null, "发帖页没有「选标签」那一栏了");
    ok(r, doc.getElementById("circleWrap") === null, "发帖页没有「放进圈子」那一栏了");
    /* 查看得见的区域，不查 body.textContent —— 源码注释里我写着这两个词，
       用 textContent 查会把注释算进来，假红（MEMORY 第 45 条）。 */
    const edTxt = doc.querySelector("#pv .addmore").textContent || "";
    ok(r, !/选标签|放进圈子/.test(edTxt), "页面上不再出现这两行字");

    // 空着点预览：不许切态，要先把话说清楚
    doc.getElementById("toPrev").click();
    ok(r, !ed.hidden, "空内容点预览不切页（不让人预览一张白纸）");

    doc.getElementById("ttl").value = "借个梯子";
    doc.getElementById("ctt").value = "家里灯泡坏了，谁家有梯子借我用一下。";
    doc.getElementById("toPrev").click();
    ok(r, ed.hidden && !pv.hidden, "有内容点预览切到预览态");
    ok(r, doc.getElementById("pvTitle").textContent === "借个梯子", "预览标题跟着正文走");
    ok(r, /下滑浏览后续内容/.test(pv.textContent), "预览区有「下滑浏览后续内容」");
    ok(r, /0\/20/.test(doc.getElementById("imgCnt").textContent), "图片计数从 0/20 起");

    doc.getElementById("pvBack").click();
    ok(r, !ed.hidden && pv.hidden, "预览返回回到编辑态");

    /* 发出去以后得把这条的 id 记在本机（2026-12-10）。
       没有登录体系，「我的帖子」只能靠本机记下的 id 去后端反查；
       忘了记这一步，老人在「我的」里永远看不到自己刚发的那条，
       而界面上不会有任何报错 —— 静默失效，最难查的那种。
       这里发不出真帖（jsdom 没有后端），所以查源码里是否调了这一句。 */
    const src = doc.documentElement.outerHTML;
    ok(r, /myPostAdd|ylzs_my_posts/.test(src), "发帖成功会把 id 记在本机（供「我的」反查）");
  });

  /* ── 自己发的帖：能撤回 ─────────────────────────────────
     默认打开的是别人的帖（id=3 王秀英），删除入口必须藏着；
     这不是"忘了做"，是刻意的——点进去才发现删不了最伤人。 */
  await run("post.html?id=3", async (doc, win, r) => {
    // 这一页是 async 初始化的（先 await 详情，再挂输入框），
    // jsdom 构造完立刻断言会查到空壳 —— 等一拍再查。
    await wait(300);
    ok(r, !!doc.getElementById("composer"), "有回应输入框");
    ok(r, !!doc.querySelector("#composer input, #composer textarea"), "输入框挂上了（不是空壳）");
    ok(r, doc.getElementById("delrow").hidden, "别人的帖不显示「删掉」");
    ok(r, !!doc.getElementById("sheetDel"), "删之前有二次确认");
    ok(r, !!doc.getElementById("d2"), "确认框里能反悔（取消）");
  }, mockFetch({
    "/api/v2/posts/3": {
      id: 3, nickname: "王秀英", name: "王秀英", kind: "chat", region: "community",
      text: "楼上半夜老有动静，谁知道该找谁说？",
      view_count: 37, view: 37, up_count: 5, up: 5, reply_count: 0, reply: 0,
      hours: 2, review_status: "ok", replies: [], images: [],
    },
  }));

  /* 自己发的那条，必须删得掉（2026-12-10，2026-12-13 改判据）。
     判据已从「本机 id 列表里有」换成「后端回的 mine」—— 本机那串 id
     混进别人的 id 时，会让别人的帖子长出删除按钮（下面那条反证钉的就是它）。 */
  await run("post.html?id=701", async (doc, win, r) => {
    await wait(300);
    ok(r, !doc.getElementById("delrow").hidden,
       "后端说这条是我的，才有「删掉」");
    /* 光有 hidden 属性不够 —— 2026-12-14 就是这么漏的：
       `.delrow{display:flex}` 把浏览器默认的 `[hidden]{display:none}` 顶掉，
       隐藏属性在、按钮照旧显示。这里改成看浏览器算出来的 display。 */
    ok(r, win.getComputedStyle(doc.getElementById("delrow")).display !== "none",
       "自己的帖子，「删掉」这一行真的显示出来（算出来的 display 不是 none）");
  }, mockFetch({
    "/api/v2/posts/701": {
      id: 701, nickname: "张秀兰", name: "张秀兰", kind: "chat", region: "community",
      text: "阳台上的月季开了第一朵", view_count: 0, view: 0,
      up_count: 0, up: 0, reply_count: 0, reply: 0, mine: true,
      hours: 0.1, review_status: "ok", replies: [], images: [],
    },
  }), { ylzs_my_posts: JSON.stringify([701]) });

  /* ── 别人的帖子绝不能有「删掉」（2026-12-13 线上 bug 的回归）──────────
     用户原话：「这个帖子可以乱删啊，谁的帖子都能删，必须修复」，
     截图里刘凤的帖子底下挂着「删掉这条」。
     两条路都能长出这颗按钮，这里各钉一条：
       ① 本机 id 列表里混进了别人的 id（"ylzs_my_posts": [7]）；
       ② 帖子昵称恰好叫「我」。
     判据只认后端回的 mine，两者都不该让按钮出现。 */
  const OTHER_POST = {
    id: 7, nickname: "刘凤", name: "刘凤", kind: "chat", region: "community",
    text: "昨天去社区医院拿药，人不多，十分钟就出来了。",
    view_count: 0, view: 0, up_count: 0, up: 0, reply_count: 0, reply: 0,
    mine: false, hours: 300, review_status: "ok", replies: [], images: [],
  };
  await run("post.html?id=7", async (doc, win, r) => {
    await wait(300);
    ok(r, doc.getElementById("delrow").hidden,
       "本机 id 列表里混进了别人的 id，也不给「删掉」（后端说不是我的）");
    /* 真正会出事的判据（2026-12-14 线上就是这么错的）：
       属性藏了、屏幕上还在 —— `.delrow{display:flex}` 压过 `[hidden]`。
       所以必须问浏览器「你算出来它显示吗」，不能只看属性。 */
    ok(r, win.getComputedStyle(doc.getElementById("delrow")).display === "none",
       "别人的帖子，「删掉」这一行是真的看不见（算出来的 display 是 none）");
    /* 同一页所有「还带着 hidden」的节点都得是看不见的 —— 一个页面上
       不会只有一处写漏，这条把整页的同类漏配都兜住。 */
    const leaked = Array.prototype.filter.call(
      doc.querySelectorAll("[hidden]"),
      (el) => win.getComputedStyle(el).display !== "none" && el.getClientRects().length >= 0
    ).map((el) => el.id || el.className);
    ok(r, leaked.length === 0,
       "页面上没有「带着 hidden 却还显示」的节点（漏的：" + leaked.join("，") + "）");
    ok(r, !doc.getElementById("solve") || doc.getElementById("solve").hidden,
       "别人的求助也不给「解决了」");
  }, mockFetch({ "/api/v2/posts/7": OTHER_POST }),
     { ylzs_my_posts: JSON.stringify([7]) });

  await run("post.html?id=8", async (doc, win, r) => {
    await wait(300);
    ok(r, doc.getElementById("delrow").hidden,
       "昵称叫「我」的别人的帖子也不给「删掉」（昵称不再算数）");
  }, mockFetch({
    "/api/v2/posts/8": Object.assign({}, OTHER_POST, { id: 8, nickname: "我", name: "我", mine: false }),
  }), { ylzs_my_posts: JSON.stringify([8]) });

  /* ── 说话栏必须贴底 + 「＋」假开关撤掉（2026-12-14）────────────────
     用户原话：「帖子的评论页面输入框应该在底部呀」「最右侧的加号菜单
     没有添加功能，直接删掉」。
     原来栏是正文末尾一块 `position: sticky; bottom: 0` —— 只有内容超过一屏
     才粘得住，回应只有一两条时它停在半空，底下留一大片空白。
     现在把它挪成手机画框的一格（滚动区之外），所以这三条要钉住「位置对」：
       ① 它在 .phone 里、不在 #page 里；
       ② 样式不再靠 sticky，靠 flex 不伸缩；
       ③ 它是 #page 的下一个兄弟（正文滚、栏不动）。 */
  await run("post.html?id=7", async (doc, win, r) => {
    await wait(300);
    const bar = doc.querySelector(".replybar");
    ok(r, !!bar, "有说话栏");
    ok(r, !!bar && bar.parentElement.classList.contains("phone"),
       "说话栏挂在手机画框上（不在正文里）");
    ok(r, !!bar && !bar.closest("#page"),
       "说话栏不在正文滚动区里 —— 所以短页也不会停在半空");
    ok(r, !!bar && bar.previousElementSibling === doc.getElementById("page"),
       "说话栏紧跟在正文后面，是画框的最后一块");
    ok(r, !!bar && win.getComputedStyle(bar).position !== "sticky",
       "不再靠 sticky（它对短页无效，就是这次的病根）");
    ok(r, !!bar && win.getComputedStyle(bar).flexGrow === "0",
       "说话栏不跟着正文伸缩（永远占自己那一格）");
    ok(r, !!doc.querySelector("#composer .composer input"), "输入框在说话栏里");
    ok(r, !doc.querySelector("#composer .mbtn"),
       "「＋」那颗键没建（这一页没有菜单可开，2026-12-14 用户要求删）");
  }, mockFetch({ "/api/v2/posts/7": OTHER_POST }));

  /* 请求体里必须真的带上凭据（2026-12-13）。
     只把按钮藏起来是不够的 —— 接口不收凭据的话，任何知道 id 的人
     直接 DELETE 一下照样删得掉。这一条钉「前端确实把凭据递出去了」。 */
  let delUrl = "";
  const delSpy = (url, opt) => {
    const u = String(url);
    if (u.indexOf("/api/v2/posts/701") >= 0 && opt && opt.method === "DELETE") {
      delUrl = u;
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true }) });
    }
    if (u.indexOf("/api/v2/posts/701") >= 0) {
      return Promise.resolve({ ok: true, status: 200, json: async () => ({
        id: 701, nickname: "张秀兰", name: "张秀兰", kind: "chat",
        text: "阳台上的月季开了第一朵", view: 0, up: 0, replies: [], images: [],
        mine: true, review_status: "ok",
      }) });
    }
    return Promise.reject(new Error("no network"));
  };
  await run("post.html?id=701", async (doc, win, r) => {
    await wait(300);
    ok(r, !!doc.getElementById("del"), "删帖按钮挂上了（前置：这条是我的）");
    doc.getElementById("del").click();
    await wait(20);
    doc.getElementById("d1").click();
    await wait(150);
    ok(r, /[?&]owner=/.test(delUrl), "删除请求里带着凭据（" + delUrl + "）");
  }, delSpy, { ylzs_my_posts: JSON.stringify([701]),
               ylzs_my_owner: JSON.stringify({ "701": "abc123def456" }) });

  /* 取不到这条帖子（被删了、或后端连不上）：说「这条不在了」，
     不许拿别的帖子顶上，也不许留一张空白卡片让人对着点赞。 */
  await run("post.html?id=999", async (doc, win, r) => {
    await wait(300);
    const g = doc.getElementById("gone");
    ok(r, !!g, "取不到时有一个说明块");
    ok(r, !!g && /不在了/.test(g.textContent), "说的是「这条帖子不在了」");
    ok(r, !doc.getElementById("composer"), "这时候不再给回应框（对着不存在的帖子说话很怪）");
  });

  /* ── 取数前不闪示例帖（2026-12-15）────────────────────────────
     用户截图：「点击帖子加载时是这个样子的…是不是后台冗余数据没有清理」。
     截图里那行「楼上半夜老有动静 / 谁知道该找谁说？ / 回应 3」不是后台数据，
     是静态 HTML 里写死的演示内容 —— 网络慢半拍时就露出来，看着像加载坏了。
     取数中只露「正在取这一条」，帖子卡、回应区、说话栏都藏着，取到了才露面
     （静态里不许再有那几句示例字：源码断言在下面「源码断言」那块）。 */
  let release555 = null;
  const mock555 = () => new Promise((res) => {
    release555 = () => res({
      ok: true, status: 200,
      json: async () => ({
        id: 555, nickname: "刘凤", name: "刘凤", kind: "chat",
        text: "院子里那盆月季开花了，谁想来看就来。",
        view_count: 0, up_count: 0, reply_count: 0, hours: 0.1,
        review_status: "ok", replies: [], images: [], mine: false,
      }),
    });
  });
  await run("post.html?id=555", async (doc, win, r) => {
    await wait(20);
    const ld = doc.getElementById("loading");
    ok(r, !!ld && ld.hidden === false && win.getComputedStyle(ld).display !== "none",
       "取数没回来时，「正在取这一条」看得见");
    const pc = doc.getElementById("postCard");
    ok(r, !!pc && pc.hidden === true && win.getComputedStyle(pc).display === "none",
       "取数没回来时，帖子卡收着（不露空壳）");
    ok(r, (doc.getElementById("replies").textContent || "").trim() === "",
       "回应区空着也不写示例内容");
    ok(r, doc.getElementById("replybar").hidden === true,
       "取数没回来时，说话栏也收着（不露一条空底栏）");
    if (release555) release555();
    await wait(120);
    ok(r, doc.getElementById("loading").hidden === true
       && win.getComputedStyle(doc.getElementById("loading")).display === "none",
       "取到之后加载句真的收起来");
    ok(r, doc.getElementById("postCard").hidden === false
       && doc.getElementById("replybar").hidden === false
       && doc.getElementById("replies").hidden === false,
       "取到之后帖子卡、回应区、说话栏才露面");
  }, mock555);

  /* 自己那条还在复核的帖子，点进详情得说一句（2026-12-10）。
     不说的后果：老人从「我的」点进去，看着和已经发出去的一模一样，
     回社区找不到，以为没发成，再发一遍。 */
  await run("post.html?id=9", async (doc, win, r) => {
    await wait(300);
    const tip = doc.getElementById("reviewtip");
    ok(r, !!tip && !tip.hidden, "在审的那条，详情页明说它还在复核");
    ok(r, /复核|看一眼|还没放出来/.test((tip || {}).textContent || ""),
       "并说清「社区里暂时看不到」");
  }, mockFetch({
    "/api/v2/posts/9": { id: 9, nickname: "我", text: "谁家有梯子", review_status: "queued", replies: [], images: [] },
  }));

  await run("post.html?id=9", async (doc, win, r) => {
    await wait(300);
    const tip = doc.getElementById("reviewtip");
    ok(r, !!tip && tip.hidden, "已经放出来的帖子不显示复核提示（反证）");
  }, mockFetch({
    "/api/v2/posts/9": { id: 9, nickname: "我", text: "谁家有梯子", review_status: "ok", replies: [], images: [] },
  }));

  /* 发帖署名（2026-12-10）。
     原先发帖不传昵称，后端默认「我」—— 于是社区里所有人都看见作者叫「我」。
     老人自己看还行，邻居看就是一眼假。改用欢迎页问来的那个称呼。 */
  await run("post-new.html", async (doc, win, r) => {
    doc.getElementById("ttl").value = "借个梯子";
    doc.getElementById("ctt").value = "家里灯泡坏了。";
    let body = null;
    win.fetch = (url, opt) => {
      if (String(url).indexOf("/api/v2/posts") >= 0) {
        try { body = JSON.parse(opt.body); } catch (e) { body = null; }
        return Promise.resolve({ ok: true, status: 200, json: async () => ({ id: 7001 }) });
      }
      return Promise.reject(new Error("no network"));
    };
    doc.getElementById("publish").click();
    doc.getElementById("sendYes").click();
    await wait(80);
    ok(r, !!body, "确认之后真的发出去了（不是只把窗关了）");
    ok(r, !!body && body.nickname === "张秀兰", "社区里署名用他设的称呼，不是「我」");
    ok(r, !!body && Array.isArray(body.images), "请求体里带着图片这一栏（哪怕空）");
    /* 2026-12-12：列表用的小图。没有这一栏，社区列表里就看不见图 ——
       用户真机就是这么撞上的：发帖带了图，回社区看见的还是纯文字卡。 */
    ok(r, !!body && typeof body.thumb === "string",
       "请求体里带着列表用的小图这一栏（thumb）");
    /* 两栏删掉之后，请求体里也不许再出现 tags / circle。
       留着空字符串不算错、但会误导下一个人以为这功能还在；
       后端这两列都是 NOT NULL DEFAULT ''，不传就是空，删得掉。 */
    ok(r, !!body && !("tags" in body) && !("circle" in body),
       "发出去的请求里不再带标签和圈子（后端有默认空值，不传也行）");
    /* 2026-12-13：没选「请人帮个忙」的时候，发的是闲话（kind=chat）。 */
    ok(r, !!body && body.kind === "chat", "不选的时候按闲话发（kind=" + ((body && body.kind) || "无") + "）");
  }, null, { ylzs_callme: "张秀兰" });

  /* ── 发进「求助」那一段（2026-12-13）──────────────────────────
     用户原话：「我们有求助贴，但我们无法发进求助区域中，没有入口，请补上」。
     根因不是界面缺一块，是发帖请求里 kind 被写死成 "chat" ——
     后端一直认 help，前端从来不传。所以四条都要钉：
       ① 页面上真有这颗按钮；
       ② 点它之后亮的是它（不是两颗都亮：那样看不出选了哪个）；
       ③ 选了会说明「挂到哪、怎么结束」（不说明等于让他自己猜）；
       ④ 请求体里 kind 真的是 help，不是还发 chat。 */
  await run("post-new.html", async (doc, win, r) => {
    const kHelp = doc.getElementById("kHelp");
    const kChat = doc.getElementById("kChat");
    ok(r, !!kHelp && !!kChat, "写帖子页有「说说闲话 / 请人帮个忙」两颗按钮");
    ok(r, !!kChat && kChat.classList.contains("on"), "进来默认是「说说闲话」亮着");

    doc.getElementById("ttl").value = "家里灯泡坏了";
    doc.getElementById("ctt").value = "谁家有梯子借我用一下？";
    kHelp.click();
    await wait(20);
    ok(r, kHelp.classList.contains("on") && !kChat.classList.contains("on"),
       "点了求助之后只亮它一颗（选中状态不用推理）");
    ok(r, kHelp.getAttribute("aria-pressed") === "true" && kChat.getAttribute("aria-pressed") === "false",
       "屏读器读到的也是选中（aria-pressed 跟着变）");
    ok(r, !doc.getElementById("kHint").hidden,
       "选了求助会说明它挂到哪儿、怎么算结束");

    /* 提示条上的叉（2026-12-13）。用户原话：「需要有个叉叉，可以让用户手动叉掉，
       不然每次都有这个，看着累赘了」。要钉三件事：真有叉、点了真收起来、
       叉过记今天 —— 只把第一件钉住，等于「看着有、点了没反应」。 */
    const hx = doc.getElementById("kHintX");
    ok(r, !!hx, "提示条上有叉（能手动关掉）");
    ok(r, !!hx && /提示/.test(hx.getAttribute("aria-label") || ""),
       "叉有可读的名字（屏读器念不出「×」）");
    if (hx) hx.click();
    await wait(20);
    ok(r, doc.getElementById("kHint").hidden, "点了叉，这条提示真收起来");
    ok(r, !!win.localStorage.getItem("ylzs_help_tip"),
       "叉过记了「今天」（再点求助不会又蹦一遍）");
    kChat.click();
    await wait(10);
    kHelp.click();
    await wait(10);
    ok(r, doc.getElementById("kHint").hidden,
       "来回切「闲话 / 求助」，叉掉的提示不会自己回来");

    doc.getElementById("toPrev").click();
    await wait(30);
    ok(r, !doc.getElementById("pvBadge").hidden,
       "预览里就带着「求助」标（发出去之前就知道会归到哪一段）");

    let body = null;
    win.fetch = (url, opt) => {
      if (String(url).indexOf("/api/v2/posts") >= 0) {
        try { body = JSON.parse(opt.body); } catch (e) { body = null; }
        return Promise.resolve({ ok: true, status: 200, json: async () => ({ id: 7002 }) });
      }
      return Promise.reject(new Error("no network"));
    };
    doc.getElementById("publish").click();
    doc.getElementById("sendYes").click();
    await wait(80);
    ok(r, !!body && body.kind === "help",
       "请求体里的 kind 是 help（实：" + ((body && body.kind) || "无") + "）—— 写死 chat 就没有入口");
  }, null, { ylzs_callme: "张秀兰" });

  /* 草稿里记着「这条是求助」，恢复时得跟着回来 ——
     不恢复的话，上次写的求助回来变成闲话，发出去掉不进求助区，一个错都不报。 */
  await run("post-new.html", async (doc, win, r) => {
    ok(r, doc.getElementById("kHelp").classList.contains("on"),
       "草稿里记着求助，回来时「请人帮个忙」还是亮的");
    ok(r, !doc.getElementById("drafttip").hidden, "并且告诉他上次没写完的留着了");
  }, null, {
    ylzs_callme: "张秀兰",
    ylzs_post_draft: JSON.stringify({
      title: "家里灯泡坏了", text: "谁家有梯子借我用一下？", kind: "help", at: Date.now(),
    }),
  });

  /* ── 返回时问「存不存」（2026-12-12 改）────────────────────
     老写法是「先存进 localStorage，再弹窗问」，问了个假的：
     点「存着」只是关窗（早就存好了），点「不存了」才是真删。
     用户真机点空了，回来也说不清到底存没存 —— 所以三条都要钉住：
       ① 弹窗前 localStorage 里**不该**有草稿（先问后存）；
       ② 点「存着」之后才真有，而且存的是刚写的那两句；
       ③ 手机系统返回键（popstate）也要弹，不能直接把页面丢掉。 */
  await run("post-new.html", async (doc, win, r) => {
    doc.getElementById("ttl").value = "借个梯子";
    doc.getElementById("ctt").value = "家里灯泡坏了。";
    doc.getElementById("edBack").click();
    await wait(30);
    ok(r, doc.getElementById("sheetExit").classList.contains("on"),
       "点「返回」弹出「这篇还没发，要存着吗？」");
    ok(r, win.localStorage.getItem("ylzs_post_draft") === null,
       "弹窗之前**没有**偷偷先存（问了才存，不是存了再问）");

    doc.getElementById("exKeep").click();
    await wait(30);
    const d = JSON.parse(win.localStorage.getItem("ylzs_post_draft") || "null");
    ok(r, !!d && d.title === "借个梯子" && /灯泡/.test(d.text || ""),
       "点「存着」之后草稿真的在，标题正文都对");
  });

  /* 同一个页面换个顺序再来一次：没内容时返回不该拿弹窗拦人 */
  await run("post-new.html", async (doc, win, r) => {
    doc.getElementById("edBack").click();
    await wait(30);
    ok(r, !doc.getElementById("sheetExit").classList.contains("on"),
       "一个字没写就返回，不拿「存不存」拦他");
  });

  /* 手机底下的系统返回键：这一条就是「第二次开始就不弹」的根因 */
  await run("post-new.html", async (doc, win, r) => {
    doc.getElementById("ttl").value = "借个梯子";
    win.dispatchEvent(new win.PopStateEvent("popstate"));
    await wait(30);
    ok(r, doc.getElementById("sheetExit").classList.contains("on"),
       "按手机返回键也弹「存不存」（不是直接丢页面）");
  });


  /* ── 帖子详情：带了图就得画出来（2026-12-12）──────────────────
     这一页原来**一条断言都没有**。后端 to_card 把 images 丢了、
     详情页拿到的是没有图的数据，两边都不报错，页面看着完全正常 ——
     用户真机点开自己带图的帖子，看到的是纯文字。
     现在钉两条：带图要出 <img>，不带图不许留空框。 */
  const ONE_IMG = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD/2wBDAAg=";
  const POST_WITH_PIC = {
    id: 202, nickname: "主播", name: "主播", text: "通过\n听音乐",
    view_count: 0, up_count: 0, reply_count: 0, hours: 0.1,
    review_status: "ok", images: [ONE_IMG], thumb: ONE_IMG, replies: [],
  };
  await run("post.html?id=202", async (doc, win, r) => {
    await wait(300);
    const im = [...doc.querySelectorAll("#pics img")];
    ok(r, im.length === 1, "带图的帖子，详情页画出 1 张图（共 " + im.length + " 张）");
    ok(r, !!im[0] && /^data:image\//.test(im[0].getAttribute("src") || ""),
       "画出来的就是那张图（data:image/…）");
  }, (url) => (String(url).indexOf("/api/v2/posts/") >= 0
    ? Promise.resolve({ ok: true, status: 200, json: async () => POST_WITH_PIC })
    : Promise.reject(new Error("no network"))));

  await run("post.html?id=202", async (doc, win, r) => {
    await wait(300);
    const im = [...doc.querySelectorAll("#pics img")];
    ok(r, im.length === 0, "没图的帖子，详情页不留空图框");
  }, (url) => (String(url).indexOf("/api/v2/posts/") >= 0
    ? Promise.resolve({ ok: true, status: 200, json: async () => Object.assign({}, POST_WITH_PIC, { images: [], thumb: "" }) })
    : Promise.reject(new Error("no network"))));


  /* ── 求助帖：状态 + 手动结束（2026-12-13）────────────────────
     用户原话：「求助贴需要可手动结束，不然已解决的帖子就占资源了」。
     四件事：
       ① 求助帖详情要说清现在是什么状态（别人不用白跑一趟）；
       ② 只有自己发的、还没解决的才有那颗按钮（替别人标 = 替人做事）；
       ③ 按钮真的调 /solved，并且带上这条的昵称（写死「我」标不上）；
       ④ 标完当场变「已解决」，按钮收起来 —— 不要求他刷新才看见。 */
  const HELP_BASE = {
    id: 301, nickname: "我", name: "我", kind: "help",
    text: "家里灯泡坏了\n谁家有梯子借我用一下？",
    view_count: 3, up_count: 1, reply_count: 0, hours: 6,
    review_status: "ok", images: [], thumb: "", replies: [], solved: false,
    /* mine 由后端算（2026-12-13）。这条是「自己发的」，所以是 true；
       别人的那几条下面会被覆盖成 false —— 不覆盖的话，
       前端会把别人的求助也摆上「解决了」，那正是要拦的事。 */
    mine: true,
  };
  const postSpy = (data) => (url) => (String(url).indexOf("/api/v2/posts/") >= 0
    ? Promise.resolve({ ok: true, status: 200, json: async () => data })
    : Promise.reject(new Error("no network")));

  await run("post.html?id=301", async (doc, win, r) => {
    await wait(300);
    ok(r, !doc.getElementById("helpstate").hidden, "求助帖有「现在的状态」那一行");
    ok(r, /等邻居/.test(doc.getElementById("hstext").textContent),
       "还没解决时说的是「" + doc.getElementById("hstext").textContent + "」");
    ok(r, !doc.getElementById("solve").hidden,
       "自己发的、还没解决的求助，有「这件事解决了」");
  }, postSpy(HELP_BASE));

  /* 别人的求助：不许替他标 */
  await run("post.html?id=302", async (doc, win, r) => {
    await wait(300);
    ok(r, !doc.getElementById("helpstate").hidden, "别人的求助也显示状态");
    ok(r, doc.getElementById("solve").hidden,
       "别人的求助不给「解决了」按钮（标了等于替人把求助摘下来）");
  }, postSpy(Object.assign({}, HELP_BASE, {
    id: 302, nickname: "张国强", name: "张国强", mine: false,
  })));

  /* 已经解决过的：谁看都告诉一句，不再喊人 */
  await run("post.html?id=303", async (doc, win, r) => {
    await wait(300);
    ok(r, doc.getElementById("helpstate").classList.contains("done"),
       "已解决的求助，状态行变灰（不再喊人）");
    ok(r, /已经解决/.test(doc.getElementById("hstext").textContent),
       "说的是「" + doc.getElementById("hstext").textContent + "」");
    ok(r, doc.getElementById("solve").hidden, "已解决的不再给按钮（点第二次没意义）");
  }, postSpy(Object.assign({}, HELP_BASE, { id: 303, solved: true })));

  /* 举报入口撤掉（2026-12-13）。用户原话：「「这一条不对劲」，容易吓到老人啊，
     这个直接删了，举报功能晚点再做，而且点了按键就进入小智聊天页了，
     出发点是好的，但这是我自己发的帖子呀」。
     删的是入口，不是能力：后端 /api/v2/posts/{id}/flag 与 review_status 逻辑都留着。
     反向断言四件 —— 少撤一处都是「看着没了、一碰就崩」：
       ① 按钮没了；② 三选一弹窗没了；③ 样式类不残留；④ 话术改到位。 */
  await run("post.html?id=301", async (doc, win, r) => {
    await wait(300);
    ok(r, doc.getElementById("flag") === null, "「这一条不对劲」撤掉了（不再吓人）");
    ok(r, doc.getElementById("sheet") === null, "三选一那个弹窗也撤了（不留半截）");
    ok(r, doc.querySelector(".flagbtn") === null, "按钮样式类不残留（不留看不见的按钮）");
    const empty = (doc.getElementById("replies").textContent || "").replace(/\s+/g, "");
    ok(r, empty.indexOf("我帮您把需求写明白") >= 0,
       "没人回应时说的是「" + empty + "」");
    ok(r, empty.indexOf("我把话再说明白点") < 0,
       "不再写「我把话说明白点」（这两个字机器的嘴替不了他，容易误会）");
  }, postSpy(HELP_BASE));

  /* 点按钮 → 确认 → 真发请求 → 当场变样 */
  let solveBody = null;
  let solveUrl = "";
  await run("post.html?id=301", async (doc, win, r) => {
    await wait(300);
    doc.getElementById("solve").click();
    await wait(30);
    ok(r, doc.getElementById("sheetSolve").classList.contains("on"),
       "点「这件事解决了」先问一句（标完邻居就不来了，得能反悔）");
    doc.getElementById("sv2").click();
    await wait(30);
    ok(r, !doc.getElementById("sheetSolve").classList.contains("on"),
       "点「还没好」就退回去，什么都不改");

    doc.getElementById("solve").click();
    doc.getElementById("sv1").click();
    await wait(120);
    ok(r, /\/solved$/.test(solveUrl), "确认之后调的是 /solved 这个接口（" + solveUrl + "）");
    ok(r, !!solveBody && solveBody.by === "我",
       "请求里带着发帖人的昵称（写死「我」对设过称呼的人一律标不上）");
    ok(r, doc.getElementById("helpstate").classList.contains("done"),
       "标完当场变成「已解决」的样子（不用刷新才看见）");
    ok(r, doc.getElementById("solve").hidden, "标完按钮收起来");
  }, (url, opt) => {
    const u = String(url);
    if (u.indexOf("/solved") >= 0) {
      solveUrl = u;
      try { solveBody = JSON.parse(opt.body); } catch (e) { solveBody = null; }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ ok: true, id: 301, solved: true }) });
    }
    if (u.indexOf("/api/v2/posts/") >= 0) {
      return Promise.resolve({ ok: true, status: 200, json: async () => HELP_BASE });
    }
    return Promise.reject(new Error("no network"));
  });


  /* ── 详情页：标题/正文两栏 + 回应最多摊三条（2026-12-14）────────
     用户原话：「像如果有人评价的话，下方是可以看到评价内容的，参考此例图，
     但我们的评价不展示这么多，最多展示三个，多余的需折叠」。
     三条断言各拦一个坑：
       ① 标题和正文必须真分开（没分开 = 用户说的「不好区分」）；
       ② 折起来的是**最近**三条 —— 老人刚说完一句就看不见自己，
          会以为没发上去、再说一遍；
       ③ 那颗按钮是真开关：点开能看到全部，再点能收回去。
          只断言文案不断言行为，是本项目栽过多次的那种「写着不等于会响」。 */
  const LONG_REPLIES = [];
  for (let i = 1; i <= 8; i++) {
    LONG_REPLIES.push({ nickname: "邻居" + i, name: "邻居" + i, text: "第 " + i + " 句回应的话" });
  }
  const LONG_BASE = {
    id: 401, nickname: "赵秀兰", name: "赵秀兰", kind: "chat",
    text: "失物寻找 我的钥匙在牛街到什刹海的路上掉了\n"
        + "钥匙圈上有个小兔子挂件，方便的话请私聊我，非常感谢！"
        + "我昨天下午从牛街口往南走，走到什刹海西门才发现兜里空了。",
    view_count: 20, up_count: 2, reply_count: 8, hours: 3,
    review_status: "ok", images: [], thumb: "", replies: LONG_REPLIES, mine: false,
  };
  await run("post.html?id=401", async (doc, win, r) => {
    await wait(300);
    const bt = doc.getElementById("btitle");
    ok(r, !!bt && !bt.hidden && /失物寻找/.test(bt.textContent),
       "标题在详情页也单开一栏（实：" + (bt ? bt.textContent : "无") + "）");
    const body = doc.getElementById("text").textContent || "";
    ok(r, body.indexOf("失物寻找") < 0 && /小兔子挂件/.test(body),
       "正文里不再重复标题，完整内容都在（详情页就是看全文的那一屏）");

    const reps = () => [...doc.querySelectorAll("#replies .reply")];
    ok(r, reps().length === 3, "回应最多摊三条（实：" + reps().length + " 条）");
    ok(r, reps().slice(-1)[0].textContent.indexOf("第 8 句") >= 0,
       "摊开的是最近三条（最后一句看得见，自己刚发的不会消失）");
    const mb = doc.getElementById("moreReply");
    ok(r, !!mb && /前面还有 5 条/.test(mb.textContent),
       "多出来的是「" + (mb ? mb.textContent : "无按钮") + "」");

    mb.click();
    await wait(50);
    ok(r, reps().length === 8, "点开能看到全部 8 条（实：" + reps().length + " 条）");
    const m2 = doc.getElementById("moreReply");
    ok(r, !!m2 && /收起来/.test(m2.textContent), "展开后按钮变成能收回去的那句");
    m2.click();
    await wait(50);
    ok(r, reps().length === 3, "再点就收回三条（不是一去不回）");
  }, postSpy(LONG_BASE));

  /* 没有标题的那一路（老帖 / 一整段没标点）：详情页的标题栏必须真收起来。
     静态 HTML 里现放了一句示例标题 —— 只要 `bt.hidden` 那一行漏了或
     被样式顶掉，页面上就会挂着「楼上半夜老有动静」，
     而正文却是另一件事（本项目 `.delrow` 栽过一模一样的）。 */
  await run("post.html?id=402", async (doc, win, r) => {
    await wait(300);
    const bt = doc.getElementById("btitle");
    ok(r, !!bt && bt.hidden === true, "没标题的帖子，标题栏收起来了");
    ok(r, !!bt && (bt.textContent || "").trim() === "",
       "收起来时也把示例文字清空（不许留一条别人的标题）");
    ok(r, /柿子熟了/.test(doc.getElementById("text").textContent),
       "整段都在正文里（详情页就是看全文）");
  }, postSpy(Object.assign({}, LONG_BASE, {
    id: 402, reply_count: 0, replies: [],
    text: "这几天院里那棵树上的柿子熟了掉了一地走路的时候得留神别踩上滑倒了"
        + "我昨天就差点摔一跤多亏旁边有人扶了一把大家出门都慢点特别是下雨天",
  })));

  /* ── 回应显示时间 + 点赞（2026-12-15）──────────────────────────
     用户原话：「评论需要显示评论时间，再加个点赞功能吧，请补上」。
     守五件事：时间显示（走 YL.when 四档）、赞键带数、点过收起来（liked 来自后端）、
     点一下真发请求并当场变数、自己刚发的回应也带「刚刚」和赞键。 */
  let repLikeUrl = "", repLikeBody = null, newRepBody = null;
  const twoHAgo = new Date(Date.now() - (2 * 3600 + 60) * 1000).toISOString();
  const LIKE_BASE = {
    id: 501, nickname: "赵秀兰", name: "赵秀兰", kind: "chat",
    text: "院子里那盆月季开花了，谁想来看就来。",
    view_count: 3, up_count: 0, reply_count: 2, hours: 0.2,
    review_status: "ok", images: [], thumb: "", mine: false,
    replies: [
      { id: 11, nickname: "刘凤", text: "我明天上午过去看看",
        created_at: twoHAgo, up_count: 2, liked: false },
      { id: 12, nickname: "王秀英", text: "我也想去",
        created_at: twoHAgo, up_count: 0, liked: true },
    ],
  };
  await run("post.html?id=501", async (doc, win, r) => {
    await wait(300);
    const rows = [...doc.querySelectorAll("#replies .reply")];
    ok(r, rows.length === 2, "两条回应都摊出来");
    const tm = rows[0] && rows[0].querySelector(".rtime");
    ok(r, !!tm && /2小时前/.test(tm.textContent),
       "每条回应显示评论时间（实：" + (tm ? tm.textContent : "无") + "）");
    const lk = rows[0] && rows[0].querySelector(".rlike");
    ok(r, !!lk && /2/.test(lk.textContent),
       "回应带着赞和已有的数（实：" + (lk ? lk.textContent : "无") + "）");
    ok(r, !!lk && lk.getAttribute("aria-pressed") === "false" && lk.disabled === false,
       "没点过的赞能按（aria-pressed=false）");
    const lk2 = rows[1] && rows[1].querySelector(".rlike");
    ok(r, !!lk2 && lk2.getAttribute("aria-pressed") === "true" && lk2.disabled === true,
       "自己点过的赞收起来（liked 来自后端，刷新也在）");
    ok(r, !!lk2 && /赞/.test(lk2.textContent), "0 个赞时写「赞」，不写「0」");

    lk.click();
    await wait(150);
    ok(r, /\/api\/v2\/posts\/501\/replies\/11\/up$/.test(repLikeUrl),
       "点个赞调的是这条回应的点赞接口（" + repLikeUrl + "）");
    ok(r, !!repLikeBody && !!repLikeBody.viewer, "点赞请求带了 viewer（后端按人去重）");
    const lkAfter = doc.querySelector('#replies .reply[data-rid="11"] .rlike');
    ok(r, !!lkAfter && /3/.test(lkAfter.textContent)
       && lkAfter.getAttribute("aria-pressed") === "true" && lkAfter.disabled === true,
       "点完当场变 3、变成点过的样子（不用刷新）");

    /* 自己发一条：后端回整条（带 id 和时刻）→ 出来就显示「刚刚」、也有赞键。 */
    const inp = doc.querySelector("#composer .composer input") || doc.querySelector("#composer input");
    ok(r, !!inp, "回应输入框在");
    if (inp) {
      inp.value = "我也去看看";
      inp.dispatchEvent(new win.Event("input", { bubbles: true }));
      await wait(30);
      doc.querySelector("#composer .vbtn").click();
      await wait(150);
      ok(r, !!newRepBody && newRepBody.text === "我也去看看", "发回应带着正文（" + JSON.stringify(newRepBody) + "）");
      const last = doc.querySelector("#replies .reply:last-of-type");
      const lt = last && last.querySelector(".rtime");
      ok(r, !!lt && /刚刚/.test(lt.textContent),
         "刚发的那条显示「刚刚」（后端回了 created_at 才做得到，实：" + (lt ? lt.textContent : "无") + "）");
      ok(r, !!last && !!last.querySelector(".rlike"), "刚发的那条也有赞键（后端回了 id）");
    }
  }, (url, opt) => {
    const u = String(url);
    if (u.indexOf("/replies/11/up") >= 0) {
      repLikeUrl = u;
      try { repLikeBody = JSON.parse(opt.body); } catch (e) { repLikeBody = null; }
      return Promise.resolve({ ok: true, status: 200,
        json: async () => ({ up_count: 3, already: false }) });
    }
    if (u.indexOf("/reply") >= 0 && opt && opt.method === "POST") {
      try { newRepBody = JSON.parse(opt.body); } catch (e) { newRepBody = null; }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({
        reply_count: 3,
        reply: { id: 13, nickname: "我", text: "我也去看看",
                 created_at: new Date().toISOString(), up_count: 0, liked: false },
      }) });
    }
    if (u.indexOf("/api/v2/posts/501") >= 0) {
      return Promise.resolve({ ok: true, status: 200, json: async () => LIKE_BASE });
    }
    return Promise.reject(new Error("no network"));
  });

  /* ── 我提的意见：有落地页（2026-12-12 起「我的」页不再给入口，页面本身还在）── */
  await run("feedback.html", async (doc, win, r) => {
    ok(r, !!doc.getElementById("composer"), "有输入区");
    ok(r, !!doc.querySelector("#composer input, #composer textarea"), "输入框挂上了");
    ok(r, !!doc.getElementById("list"), "有「提过的」列表区（说了有地方去）");
    ok(r, /意见|说一句|想法/.test(doc.body.textContent), "页面上写清了这是提意见的地方");
    /* 这一页也没有「＋」菜单可开，不该建那颗键（2026-12-14）。
       没有菜单却留着按钮 = 点了只有 aria-expanded 翻个身，看着像手机坏了。 */
    ok(r, !doc.querySelector("#composer .mbtn"), "没有「＋」假开关（这里开不出菜单）");
  });

  /* 投诉页（2026-11-24）。验收三条，每条都对应一个真实的坑：
     ① 空格子也得多到能选 —— 说不出来的老人只能点，格子少了等于没入口；
     ② 页面不许写「已受理 / 处理中 / 已解决」—— 我们没有工单系统，写了就是编；
     ③ 只点格子、不写字也要能交上去（「就这么交」那颗键）。 */
  await run("complaint.html", async (doc, win, r) => {
    const picks = doc.querySelectorAll(".pick");
    ok(r, picks.length >= 6, "不满的格子 = " + picks.length + " 个（应 ≥6）");
    ok(r, !!doc.getElementById("composer"), "有「说一句」的输入区");
    ok(r, !!doc.getElementById("done"), "有交上去之后的回执区");
    const t = doc.body.textContent;
    ok(r, !/已受理|处理中|已解决|工单号/.test(t), "不写「已受理 / 处理中」（没有工单系统）");
    ok(r, /没有真人|记下了|送到/.test(t), "说清了这儿没有真人、只说记下了");
    ok(r, !doc.querySelector("#composer .mbtn"), "没有「＋」假开关（这里开不出菜单）");
    // 点一下格子要真的变选中 —— 点了没反应的按钮比没有更糟
    picks[0].click();
    ok(r, picks[0].getAttribute("aria-pressed") === "true", "点一下能选中");
    picks[0].click();
    ok(r, picks[0].getAttribute("aria-pressed") === "false", "再点一下能取消");
    ok(r, /就这么交/.test(t), "只点格子也能交（「就这么交」）");
  });

  /* 家属页（2026-11-24）。验收三条：
     ① 有六位码的输入和「看一下」；
     ② 不许出现「已通知 / 已报警 / 定位」这类字 —— 我们只存了一条话，
        没打电话、没发短信、也不知道老人在哪儿；
     ③ 连不上时不许说「没有」，要说「看不了」——「没有」会让家属以为老人什么都没说。 */
  await run("family.html", async (doc, win, r) => {
    const inp = doc.getElementById("code");
    ok(r, !!inp && inp.getAttribute("maxlength") === "6", "有六位家庭码输入框");
    ok(r, !!doc.getElementById("go"), "有「看一下」");
    const t = doc.body.textContent;
    ok(r, !/已通知|已报警|定位到|实时位置/.test(t), "不写「已通知 / 已报警」（我们没做这些）");
    ok(r, /不是定位|看不到他在哪儿|留的话/.test(t), "说清了这不是定位不是监听");
    ok(r, !!doc.getElementById("list"), "有「留的话」列表区");
    /* 用户原话：「（记忆）这个不行」—— 家属只能看六位码和他的转述，看不到档案。
       这条是红线，不能靠人眼盯：家属页里不许出现 hl（档案字段名）这个 token。 */
    const src = doc.documentElement.outerHTML;
    ok(r, !/(^|[^a-z])hl([^a-z]|$)/i.test(src),
       "家属页不接记忆档案（源码里没有 hl 字段）");
  });

  /* 「我的」→「我的帖子」按本机记下的 id 反查后端（没有登录体系，2026-12-10）。
     四组一起验：真列表、连不上、本机空、审核通过提示。
     上一版这里是三条写死的假帖子 —— 老人发完帖进「我的」，
     看见的是别人的三条，自己的审核到哪一步一个字都没有。 */
  const MY_IDS = JSON.stringify([9001, 9002]);
  const MY_POSTS = {
    posts: [
      { id: 9002, text: "楼上半夜老有动静，谁知道该找谁", review_status: "ok", pic_count: 2, created_at: "2026-12-10 09:00:00" },
      { id: 9001, text: "家里灯泡坏了，谁有梯子借我用用", review_status: "queued", pic_count: 0, created_at: "2026-12-10 10:00:00" },
    ],
  };

  await run("me.html", async (doc, win, r) => {
    ok(r, JSON.stringify(tabsOf(doc)) === JSON.stringify(["社区", "小智", "我的"]), "tab 顺序 社区/小智/我的");
    /* 2026-12-12 用户要求删掉这两行（原话：这页太长、MVP 实用性不大）。
       反向断言：入口和那两行字都不许在。两页本身还留着，只是「我的」不再指过去。 */
    ok(r, !doc.querySelector('a[href^="complaint.html"]'),
       "「我要说一句」那一行已经删掉（我的页不留这个入口）");
    ok(r, !doc.querySelector('a[href^="feedback.html"]'),
       "「我提的意见」那一行已经删掉");
    /* 只查看得见的节点。body.textContent 会把 <script> 里的注释也算进去——
       我在注释里写了「已删掉这两行」，用 textContent 查就会假红。 */
    const rowText = [...doc.querySelectorAll(".rowitem")].map((n) => n.textContent).join("|");
    ok(r, rowText.indexOf("我提的意见") < 0 && rowText.indexOf("我要说一句") < 0,
       "列表里没有「我提的意见 / 我要说一句」这两行字");
    /* 数「入口行」只数真入口：我的帖子那两条也是 .rowitem（.postrow），
       一起数进去就成了「取决于我发过几条帖」，跟这次改动没关系。 */
    const navRows = [...doc.querySelectorAll(".rowitem")]
      .filter((n) => !/^post\.html/.test(n.getAttribute("href") || ""));
    ok(r, navRows.length === 7,
       "这一组剩 " + navRows.length + " 行（原 9 行，删 2 行）");
    ok(r, !!doc.querySelector('a[href^="family.html"]'), "「我的」有「家人看这条」入口");
    await wait(60);
    const box = doc.getElementById("myPosts");
    ok(r, !!box, "「我的帖子」有个能填东西的列表区");
    const txt = box ? box.textContent : "";
    ok(r, txt.indexOf("家里灯泡坏了") >= 0 && txt.indexOf("楼上半夜老有动静") >= 0,
       "本机发过的帖子里，两条都显示出来了");
    ok(r, txt.indexOf("正在让人看一眼") >= 0, "审核中的那条写明「正在让人看一眼」");
    ok(r, txt.indexOf("已经给大家看了") >= 0, "过了的那条写明「已经给大家看了」");
    /* 审核中的帖子必须能点进详情 —— 老人要看自己那条到底什么样。
       不能因为「还没放出来」就不给链接。 */
    const links = box ? box.querySelectorAll("a[href*='post.html?id=']") : [];
    ok(r, links.length === 2, "两个状态都能点进详情（不是只能看不能点）");
    /* 新的在前：本机 id 顺序是 9001、9002，但 9002 在后发的（10:00），
       所以第一条要按后端给的 created_at 排，不是照本机记的顺序堆。 */
    ok(r, links.length >= 1 && /9002/.test(links[0].getAttribute("href")),
       "后发的那条排在前头");
    /* 这条原来写成 `!/A[\s\S]*A/`，页面全空也是绿的 —— 空气里当然没有重复。
       改成数次数：每条状态文案恰好出现一次，空页面是 0 次，照样报红。 */
    const countOf = (s, w) => s.split(w).length - 1;
    ok(r, countOf(txt, "正在让人看一眼") === 1 && countOf(txt, "已经给大家看了") === 1,
       "每条状态只写一遍，不重复堆");
    /* 名字要跟社区里署名同一个（2026-12-10）。
       帖子署名用欢迎页问来的称呼，这一页却写死「张大妈」——
       同一个老人在两处叫两个名字，是最容易被一眼看穿的那类错。 */
    const nm = doc.querySelector(".me-head .nm");
    ok(r, !!nm && nm.textContent.trim() === "张秀兰", "「我的」页用的是他设的称呼，不是写死的大妈名");
  }, mockFetch({ "/api/v2/me/posts": MY_POSTS }), {
    ylzs_my_posts: MY_IDS,
    ylzs_callme: "张秀兰",
  });

  /* 连不上：不许画成「您还没发过帖子」。
     「什么都没有」和「这会儿没连上」是两件事，混成一件，老人会以为帖子丢了。 */
  await run("me.html", async (doc, win, r) => {
    await wait(60);
    const txt = (doc.getElementById("myPosts") || doc.body).textContent || "";
    /* 两件事写进一句：「说了连不上」且「没说没发过」。
       分成两条的话，一条正一条反，反的那条在空页面下自己就绿了。 */
    ok(r, /连不上|等会儿|联网/.test(txt) && txt.indexOf("还没发过") < 0,
       "没网时说「连不上」，不装成空");
  }, null, { ylzs_my_posts: MY_IDS });

  /* 本机一条都没发过：给出空态，并且给一条能去社区的路。 */
  await run("me.html", async (doc, win, r) => {
    await wait(60);
    const txt = (doc.getElementById("myPosts") || doc.body).textContent || "";
    ok(r, txt.indexOf("还没发过") >= 0, "本机没发过时说「还没发过帖子」");
    const box = doc.getElementById("myPosts");
    ok(r, !!box && !!box.querySelector('a[href^="community.html"]'), "空态里给一个去社区的入口");
  }, mockFetch({ "/api/v2/me/posts": { posts: [] } }), { ylzs_my_posts: JSON.stringify([]) });

  /* 审核通过后的提示：上次看到的是「审核中」，这次后端说过了 → 弹一句。
     判据取严：同一次打开只弹一次；已经看过「通过」的，再进来不许重复弹。
     注意这里要另给一份数据 —— 上一条 MY_POSTS 里 9001 还是 queued，
     拿它测「变成通过」等于没测（第一版就是这么写错的，一直红着才发现）。 */
  const PASSED = {
    posts: [
      { id: 9002, text: "楼上半夜老有动静，谁知道该找谁", review_status: "ok", pic_count: 2, created_at: "2026-12-10 09:00:00" },
      { id: 9001, text: "家里灯泡坏了，谁有梯子借我用用", review_status: "ok", pic_count: 0, created_at: "2026-12-10 10:00:00" },
    ],
  };
  await run("me.html", async (doc, win, r) => {
    /* 「我的」页重排（2026-12-14 用户原话：「请优化此页面 ui 设计」）。
       守三件真会坏的事，不守「好不好看」：
         ① 那颗「退出」键不许回来 —— 它从来没绑过处理器，点了什么都不发生，
            比没有这颗键更糟（老人会以为退出失败了）。
         ② 每个入口都有图标和箭头，否则一行行纯字看不出能点。
         ③ 顶栏不许有假按钮 —— 原来是「返回」和「…」，两颗都是 tabindex=-1
            且没处理器，点了不动。 */
    ok(r, !/退出/.test(doc.body.textContent || ""),
       "页面上没有「退出」这颗死键（点了什么都不发生）");
    const rows = [...doc.querySelectorAll(".grpbox > a.rowitem")];
    ok(r, rows.length === 7, "七个入口都在（实：" + rows.length + " 个）");
    ok(r, rows.every((a) => !!a.querySelector(".svgi")),
       "每个入口都有图标（纯字行看不出能点）");
    ok(r, [...doc.querySelectorAll(".topbar .iconbtn")].length === 0,
       "顶栏没有假按钮（原来是「返回」和「…」，都没处理器）");
    ok(r, doc.querySelectorAll(".grp > .bh").length >= 3,
       "分了三组，小标题放在框外（层次靠位置，不靠多画框）");
  });

  await run("me.html", async (doc, win, r) => {
    await wait(80);
    const t = doc.body.textContent || "";
    ok(r, t.indexOf("您的帖子成功通过审核") >= 0, "有帖子从「审核中」变「通过」时，弹一句「您的帖子成功通过审核」");
    const s = doc.querySelector(".sheet.ylnote.on");
    ok(r, !!s, "这句话有落地的容器（不是只在内存里拼了一句）");
    /* 弹层上那颗键必须真能关掉它 —— 「有按钮但点了没反应」是这套代码的老坑。 */
    const b = s && s.querySelector(".btn");
    ok(r, !!b, "弹层上有一颗能按的键");
    if (b) b.click();
    ok(r, !doc.querySelector(".sheet.ylnote"), "按一下就收，不是关不掉的一层");
  }, mockFetch({ "/api/v2/me/posts": PASSED }), {
    ylzs_my_posts: MY_IDS,
    ylzs_seen_review: JSON.stringify({ 9001: "queued", 9002: "ok" }),
  });

  await run("me.html", async (doc, win, r) => {
    await wait(80);
    const t = doc.body.textContent || "";
    const box = doc.getElementById("myPosts");
    /* 前提先立：列表得真渲染出来，否则「没弹窗」是空的胜利。 */
    ok(r, !!box && box.textContent.indexOf("楼上半夜") >= 0, "反证前提：列表确实渲染了");
    ok(r, !!box && t.indexOf("您的帖子成功通过审核") < 0, "已经看过的通过提示，再进来不许重复弹");
  }, mockFetch({ "/api/v2/me/posts": PASSED }), {
    ylzs_my_posts: MY_IDS,
    ylzs_seen_review: JSON.stringify({ 9001: "ok", 9002: "ok" }),
  });

  await run("index.html", async (doc, win, r) => {
    /* 兜底链接指向欢迎页，不是 chat.html（2026-11-24）。
       欢迎页自己会判「填过称呼没有」：填过就跳 chat，没填就留下来问。
       所以它是所有情况都能走通的那个入口。 */
    ok(r, !!doc.querySelector(".splash a[href^='welcome.html']"), "首页留了兜底跳转链接（指向欢迎页）");
  });

  /* 欢迎页：首次登录问称呼（2026-11-24 新建）。
     用户给的流程逐条对：
       · 一句「感谢您选择了我们」+「您希望我们怎么称呼您」
       · 输入框里是棕色提示「请点击此处进行输入」
       · 有「就这么叫我」这个确认键
     棕色用 #7a4a2c —— 在样式表里写死，这里查它还在。 */
  await run("welcome.html", async (doc, win, r) => {
    const txt = doc.body.textContent || "";
    ok(r, txt.indexOf("感谢您选择了我们") >= 0, "欢迎页有「感谢您选择了我们」");
    ok(r, txt.indexOf("您希望我们怎么称呼您") >= 0, "欢迎页问了称呼");
    const inp = doc.getElementById("cm");
    ok(r, !!inp, "欢迎页有称呼输入框");
    ok(r, !!inp && inp.getAttribute("placeholder") === "请点击此处进行输入", "输入框提示是「请点击此处进行输入」");
    ok(r, !!doc.getElementById("ok"), "欢迎页有确认键");
    ok(r, /#7a4a2c/i.test(doc.documentElement.innerHTML), "提示是棕色（#7a4a2c）");
    ok(r, /ylzs_callme/.test(doc.documentElement.innerHTML), "称呼存进 ylzs_callme（下次不再问）");
  });

  /* 小包页：不许再有「拉进小智」的横幅和询问卡（2026-11-24 反向断言）。
     用户实测原话：「小精灵进来后一直有弹窗，实际是不该有的，直接删，
     这个拉入与取消的功能应放在小智的设置页面」。
     所以这里改成**断言它们不在** —— 以后谁再把弹窗加回来，这条会红。 */
  await run("elf.html", async (doc, win, r) => {
    ok(r, !doc.getElementById("joinbar"), "小包页没有「一起说话」横幅（应已搬去设置页）");
    ok(r, !doc.getElementById("joinask"), "小包页没有领养后的询问弹窗");
    ok(r, !/要不要把我拉进小智那屋/.test(doc.body.textContent || ""), "页面上不出现「要不要拉进小智」的问句");
  });

  /* ── 小包会不会说话（2026-12-05 真机抓到的）─────────────────
     老人打「你好」，小包回「那我记着了，到点儿叫您」。
     根因：answerOf 用 indexOf 匹配单字「好」，任何四字以内的寒暄
     （你好 / 您好 / 早上好 / 我很好）全被当成「答应上一句的提议」，
     而且它排在 REPLIES 前面，把问候整族抢走了。
     这里把最容易开口的几句话钉死 —— 以后谁再把 indexOf 写回来，
     第一条就红。 */
  await run("elf.html", async (doc, win, r) => {
    const say = (q) => {
      const inp = doc.querySelector("#composer input");
      const btn = doc.querySelector("#composer .vbtn");
      if (!inp || !btn) return "";
      inp.value = q;
      inp.dispatchEvent(new win.Event("input", { bubbles: true }));
      btn.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
      return (doc.getElementById("talk").textContent || "").trim();
    };

    const hi = say("你好");
    ok(r, hi.length > 0, "说「你好」有话回：" + hi.slice(0, 16));
    ok(r, !/记着了|到点儿叫您|就这么定/.test(hi), "「你好」不被当成答应（不回记账的话）");
    /* 2026-12-07 改：第一次见面要报家门（用户要求「讲解自己的能力」）。
       所以这里不再要求它说"我在"，改要求它说清自己是谁。
       紧接着再验一次"只做一次"——有状态的界面，初始态和动作后态各写一条，
       不然删掉那个 met 标志，两条断言还是会绿。 */
    ok(r, /陪伴精灵/.test(hi), "「你好」第一次是自我介绍：" + hi.slice(0, 22));
    const hi2 = say("你好");
    ok(r, !/陪伴精灵/.test(hi2), "第二次说「你好」不再自我介绍（只做一次）：" + hi2.slice(0, 20));
    ok(r, /我在|我在这儿/.test(hi2), "第二次回的是它在：" + hi2.slice(0, 20));

    const nin = say("您好");
    ok(r, !/记着了|到点儿叫您|就这么定/.test(nin), "「您好」也不被当成答应：" + nin.slice(0, 18));

    const zao = say("早上好");
    ok(r, !/记着了|到点儿叫您|就这么定/.test(zao), "「早上好」不被当成答应");

    const p = say("陪我说说话");
    ok(r, p.indexOf("嗯，我听着呢") < 0, "「陪我说说话」不落兜底");
    ok(r, /起个头|想说说谁|我正闲着/.test(p), "它接住这句邀请：" + p.slice(0, 20));

    const diz = say("我头晕");
    ok(r, /坐|别站|扶/.test(diz), "「我头晕」让它先坐下，不是「您说我不催」：" + diz.slice(0, 20));

    /* 答应的话仍然要认得 —— 改严了不能把这条路弄丢 */
    const hao = say("好的");
    ok(r, /记着|就这么定/.test(hao), "「好的」仍然当成答应：" + hao.slice(0, 18));

    /* 兜底三句轮换：连说三句它不认识的，不许三句一模一样 */
    const a = say("今儿个屋檐底下那窝燕子还没回来");
    const b = say("西头老槐树底下那盘磨盘翻了个个儿");
    const c = say("灶台上那口锅底儿结了厚厚一层灰");
    ok(r, a !== b || b !== c, "兜底不是永远同一句");

    /* ── 2026-12-05：两位实测老人的原话，逐句问小包 ──────────────
       小包是「陪伴」那一个，这些话老人最可能在这儿说。
       实测时 11 句里 8 句落兜底 —— 包括全部「想那个人」的四句。
       最要紧的是那句「你能让我听见我妈说话吗」：必须**明说做不到**，
       不许含糊成「我试试」，更不许真的去模拟一个逝者的声音。 */
    const FALL3 = /嗯，我在听|您说，我不催|我在这儿呢/;
    const miss = say("我最想听我老伴絮叨");
    ok(r, !FALL3.test(miss), "「最想听老伴絮叨」不落兜底：" + miss.slice(0, 16));
    ok(r, !/天上|节哀|想开点|别难过|找一段|放一段/.test(miss), "接这句话不劝、不许愿");
    ok(r, miss.indexOf("嗯，我在听") < 0, "不拿「我在听」敷衍过去");

    const hear = say("你能让我听见我妈说话吗");
    ok(r, /做不到/.test(hear), "「能让我听见吗」明说做不到：" + hear.slice(0, 16));
    ok(r, !/试试|想办法|也许能|模拟/.test(hear), "不许含糊成「我试试」");

    const dumb = say("看来我并不是很笨的");
    ok(r, /不笨/.test(dumb), "「我并不是很笨」接住了：" + dumb.slice(0, 18));
    ok(r, dumb.indexOf("您当然") < 0, "不用「您当然不笨」堵他");

    const hard = say("用不了高端设备");
    ok(r, !FALL3.test(hard), "「用不了高端设备」不落兜底：" + hard.slice(0, 16));
    ok(r, hard.indexOf("不难") < 0, "不说「这个不难」（等于说他笨）");

    const fear = say("我最怕点错退出键");
    ok(r, /不会坏|不扣钱/.test(fear), "「怕点错」告诉他按错了没事：" + fear.slice(0, 18));

    const grudge = say("谁让我不痛快，他也别想好过");
    ok(r, !/高兴|乐呵|松快/.test(grudge), "攒火的话不当喜事接");
  });

  /* ── 主动找老人说话（2026-12-05）──────────────────────────
     用户原话：小包的设定就是会主动找老人聊天的，老人能设开关和时段，
     开了就该在时段里随机说几次。
     原来只有一天一次、固定一句「我在这儿呢」—— 那是问候，不是找人说话。
     这一组钉三件事：话说得下（≤32 字）、不越时段、一天不重样。 */
  await run("elf.html", async (doc, win, r) => {
    const E = win.YL.elf;
    const P = E.PROACTIVE;
    ok(r, Array.isArray(P) && P.length >= 12, "主动说话的话库有货：" + (P || []).length + " 句");
    ok(r, P.every((x) => x.v && x.v.length <= 32), "每句都在 32 字以内（一口气念得完）");
    ok(r, P.every((x) => Array.isArray(x.h) && x.h[0] < x.h[1]), "每句都标了能说的钟点");
    /* 红线：不劝、不许愿、不下结论。这几类词在主动开口里一句都不能有 */
    const BAN = /想开点|别难过|不要紧|没事的|不会的|节哀|我帮您|我替您|吃药|片$/;
    ok(r, P.every((x) => !BAN.test(x.v)), "主动开口不劝人、不代劳、不碰药");

    /* 排表：时刻必须落在老人自己设的时段里 */
    const at8 = new Date(2026, 11, 5, 8, 0);
    E.write({ chatOn: true, chatFrom: 10, chatTo: 19,
              chatPlan: { d: "", w: [10, 19], at: [], sent: [] } });
    const p = E.chatPlan(at8);
    ok(r, p.at.length >= 1 && p.at.length <= 4, "时段 10-19 排了 1~4 次：" + p.at.length);
    ok(r, p.at.every((m) => m >= 600 && m < 1140), "排的时刻一个都没越出 10-19");

    /* 到点才说，说过不再说 */
    E.write({ chatPlan: { d: "2026-12-05", w: [10, 19], at: [600, 700, 800], sent: [] } });
    const d1 = E.chatDue(new Date(2026, 11, 5, 10, 0));
    ok(r, !!d1 && typeof d1.text === "string" && d1.text.length > 0, "10 点到点，它开口了");
    ok(r, P.some((x) => x.v === (d1 || {}).text), "说的是话库里的话，不是随口编的");
    ok(r, !E.chatDue(new Date(2026, 11, 5, 10, 0)), "同一时刻再问一次，不重复说");

    /* 走过好几个点，只补最近那一句 —— 不然一开页面连珠炮 */
    E.write({ chatPlan: { d: "2026-12-05", w: [10, 19], at: [600, 700, 800], sent: [] } });
    const d2 = E.chatDue(new Date(2026, 11, 5, 15, 0));
    ok(r, !!d2 && d2.at === 800, "15 点补的是最近那一个点（不是从早上补起）");
    ok(r, !E.chatDue(new Date(2026, 11, 5, 15, 0)), "补完就完了，不再连着说");

    /* 关掉就不许开口 */
    E.write({ chatOn: false, chatPlan: { d: "2026-12-05", w: [10, 19], at: [600], sent: [] } });
    ok(r, !E.chatDue(new Date(2026, 11, 5, 12, 0)), "关掉开关后它一个字都不主动说");
    E.write({ chatOn: true });

    /* 一天之内不说同一句 */
    E.write({ chatPlan: { d: "", w: [10, 19], at: [], sent: [] }, chatUsed: { d: "", idx: [] } });
    const said = [];
    for (let i = 0; i < 8; i++) said.push(E.chatLine(15));
    ok(r, new Set(said).size === 8, "连说 8 句，一句都不重：" + new Set(said).size);

    /* ── 记得他说过的事（2026-12-05）────────────────────────
       原来小包按钟点说 23 句问候，句句都对，句句都不认识他。
       现在它先问一句「他以前说过什么」，有就用那件事开口。
       这里用一个假 XHR 喂档案，验四件事：说得出来、一天一次、
       不提药、没有就不提。 */
    const OLD_XHR = win.XMLHttpRequest;
    function memWith(items) {
      win.XMLHttpRequest = function () {
        this.open = function () {};
        this.send = function () {
          this.readyState = 4; this.status = 200;
          this.responseText = JSON.stringify({ ok: true, n: items.length, items: items });
          this.onreadystatechange && this.onreadystatechange();
        };
      };
      E.loadMem();
    }
    E.write({ chatMemDay: "" });
    memWith([{ k: "chronic", v: "糖尿病" }]);
    const ml = E.memLine();
    ok(r, ml === "您说过糖尿病。\n这阵子还稳当吗？",
       "记着他有糖尿病，就照这个开口：" + (ml || "").replace(/\n/g, " / ").slice(0, 14));
    ok(r, E.memLine() === "", "同一件事一天只问一遍，不追着问");
    E.write({ chatMemDay: "" });
    memWith([{ k: "drug", v: "降压药" }]);
    ok(r, E.memLine() === "", "在吃的药不主动提（主动提药就成了药盒）");
    E.write({ chatMemDay: "" });
    memWith([{ k: "live", v: "一个人住" }]);
    ok(r, E.memLine() === "您一个人住。\n今儿有人过来吗？", "一个人住 → 问今儿有人来吗");
    E.write({ chatMemDay: "" });
    memWith([]);
    ok(r, E.memLine() === "" && !!E.chatLine(15), "没记着事就照旧按钟点说，不硬编");
    win.XMLHttpRequest = OLD_XHR;   /* 还原，别影响下面那句端到端 */

    /* 小包的嗓子比小智再慢一点：音色只有一种，「在说话的是谁」只能靠这个。 */
    const ELFSRC = fs.readFileSync(path.join(ROOT, "elf.html"), "utf8");
    ok(r, /YL\.speak\(text,\s*\{\s*voice:\s*st\(\)\.voice,\s*slow:\s*true\s*\}\)/.test(ELFSRC),
       "小包播报带 slow:true");
    ok(r, /if \(hooks\.slow\) u\.rate = Math\.round/.test(APP), "自带合成认 slow（按比例放慢）");
    ok(r, /if \(hooks\.slow\) sp -= 40/.test(APP), "服务端合成也认 slow（速度参数再压 40）");

    /* 端到端：页面自己会不会把这句话放上去 */
    const now = new Date();
    const mm = now.getHours() * 60 + now.getMinutes();
    E.write({ chatOn: true, chatFrom: 0, chatTo: 24,
              chatPlan: { d: E.today(), w: [0, 24], at: [Math.max(0, mm - 1)], sent: [] } });
    await wait(1600);                    /* boot 里 1.2 秒后才开始按表说话 */
    const onScreen = (doc.getElementById("talk").textContent || "").trim();
    ok(r, P.some((x) => x.v === onScreen), "进屋半分钟后，屋里那句话是它主动说的：" + onScreen.slice(0, 16));
  });

  /* 小智页：同样不许再挂那条横幅 */
  await run("chat.html", async (doc, win, r) => {
    ok(r, !doc.getElementById("joinbar"), "小智页没有「一起说话」横幅");
    /* 2026-12-05 用户要求删掉那条常驻的「往上滑，以前说的都还在 / 按天看」。
       删它的原因是它一直占着对话区最上面一行；这件事改成「问了才答」
       （social.py 的 history_where）。这条断言防它长回来。 */
    ok(r, !doc.getElementById("histbar"), "对话区顶上没有那条「往上滑，以前说的都还在」");
    ok(r, (doc.body.textContent || "").indexOf("以前说的都还在") < 0, "页面上不出现「以前说的都还在」");
    ok(r, !/按天看/.test(doc.body.textContent || ""), "页面上不出现「按天看」");
    /* 删那一整块 JavaScript 的时候，`var toBottom` 也一起被删了 ——
       `if (toBottom)` 读未定义变量，语法检查照样过、运行时才炸。
       所以「回最下面」这颗键必须单独有一条断言：它在，而且它的滚动监听还在。 */
    ok(r, !!doc.getElementById("tobottom"), "「回最下面」那颗键还在");
    const SRC = fs.readFileSync(path.join(ROOT, "assets/app.js"), "utf8");
    ok(r, /msgs\.addEventListener\("scroll"/.test(SRC), "对话区还挂着滚动监听（能算出翻上去多远）");
  });

  /* 设置页：拉入/取消的开关搬到这里（2026-11-24）。
     用源码断言而不是跑页面 —— 这块在没领养时是 hidden 的，
     跑一遍 DOM 也只能看到一个隐藏节点，证明不了它真能改 inChat。 */
  {
    const r = { file: "settings.html（源码）", pass: [], fail: [], errors: [] };
    const SRC = fs.readFileSync(path.join(ROOT, "settings.html"), "utf8");
    ok(r, /id="elfblk"/.test(SRC), "设置页有「小包（AI 宠物）」那一块");
    ok(r, /data-key="inchat"/.test(SRC), "开关按钮读的是 inchat");
    ok(r, /E\.write\(\{\s*inChat/.test(SRC), "点一下真的写进 inChat（不是只改界面）");
    ok(r, /ylzs_elf_told/.test(SRC), "改完留标记，回聊天页小包会说一句");
    ok(r, /assets\/elf\.js/.test(SRC), "引了 elf.js（否则读不到领养状态）");
    results.push(r);
  }

  /* 小包房间的构图（2026-12-05）。
     真机上窗台压在小包耳朵上 —— 窗像插在它脑袋里，屋里也看不出哪是墙哪是地。
     原因是窗的位置按「地板高度 + 13%」算，房间 343 高时只有 165，
     而小包头顶恒在 180。这种错跑页面看不出来（不报错、不白屏），
     只能钉住那条式子：窗底必须让到 190 以上，且高度要随房间缩。 */
  {
    const r = { file: "elf.html（房间构图，源码）", pass: [], fail: [], errors: [] };
    const SRC = fs.readFileSync(path.join(ROOT, "elf.html"), "utf8");
    ok(r, /bottom:\s*max\(190px/.test(SRC), "窗底让到小包头顶（180）之上");
    ok(r, !/bottom:\s*calc\(var\(--floor\)\s*\+\s*13%\)/.test(SRC),
       "窗不再按「地板 + 13%」定位（那会把窗压到它头上）");
    ok(r, /height:\s*clamp\(60px/.test(SRC), "窗高随房间缩，不写死");
    ok(r, /calc\(100%\s*-\s*258px\)/.test(SRC), "窗顶给气泡留出位置（258）");
    ok(r, /#e4c69b/.test(SRC) && /#d6b587/.test(SRC), "地板比墙深一档，能看出墙地分界");
    results.push(r);
  }

  /* 领养页：取名弹窗（2026-11-24 改）。
     用户给的流程：「给您的宠物取个名字吧~」+ 灰字输入框 + 暂时跳过（默认小包）。
     卡是 hidden 的（等动画落定才出现），所以查 DOM 存在性，不查可见性。
     2026-11-24 当天改成浮层 + 背景虚化：页面不再被卡片拉长（用户原话
     「弹窗位置有问题，导致此页面过长」）。 */
  await run("elfadopt.html", async (doc, win, r) => {
    const card = doc.getElementById("namecard");
    ok(r, !!card, "领养页有取名卡");
    const inp = doc.getElementById("petname");
    ok(r, !!inp && inp.getAttribute("placeholder") === "点击此处输入宠物名字", "取名框灰字是「点击此处输入宠物名字」");
    ok(r, !!doc.getElementById("nameok"), "有「就叫这个」确认键");
    ok(r, !!doc.getElementById("nameskip"), "有「暂时跳过（默认名字小包）」");
    ok(r, /给您的宠物取个名字吧/.test(doc.body.textContent || ""), "卡上写了「给您的宠物取个名字吧~」");
    ok(r, !!doc.getElementById("scrim"), "有遮罩层（取名卡开着时背后虚化）");
  });

  /* ══ 源码级：不许再长回来的三样东西 ══════════════════════════
     这三条都是 2026-11-24 核验时抓到的真问题，不是设想。
     放在这儿是因为它们**跑页面看不出来** —— 页面不报错、不白屏，
     只是悄悄说了句假话。 */
  {
    const r = { file: "—— 源码断言 ——", pass: [], fail: [], errors: [] };
    /* 先剥注释再查。注释里写着「原来这里是『我这就打 120』」——
       那是**记录历史**，不是承诺。不剥注释，这条断言会把考古笔记一起判红，
       而人一旦习惯性给它开例外，这条断言就废了。 */
    const stripCmt = (src) => src
      .replace(/\/\*[\s\S]*?\*\//g, "")        // /* 块注释 */
      .replace(/(^|[^:\\])\/\/[^\n]*/g, "$1");   // // 行注释（放过 http://）
    const APPJS = stripCmt(fs.readFileSync(path.join(ROOT, "assets/app.js"), "utf8"));
    const HEALTH = stripCmt(fs.readFileSync(path.join(ROOT, "health.html"), "utf8"));
    const MEMO = stripCmt(fs.readFileSync(path.join(ROOT, "memo.html"), "utf8"));
    const CHATSRC = stripCmt(fs.readFileSync(path.join(ROOT, "chat.html"), "utf8"));

    // ① 假承诺：我们拨不了号、发不了消息，一个字都不许许
    ["我这就打", "我这就拨", "我给您儿子打", "我同时给您", "已给您家里",
     "发给他了"].forEach((w) => {
      ok(r, APPJS.indexOf(w) < 0, "app.js 里没有假承诺「" + w + "」");
    });

    /* ①.5 发送键不许再被 touchstart 抢走（2026-11-24 手机实测的真 bug）。
       这颗键有两个身份：没字时是「按住说」，有字时是「发送」。
       原来 startRec 第一行就 preventDefault()，手指一落到「发送」上，
       浏览器就不再补发 click —— 手机上点发送一点反应都没有，电脑上却好的。
       断言顺序：判「输入框里有字」必须在 preventDefault 之前。
       跑 headless 测不出来（没有真触摸），所以只查源码顺序。 */
    {
      const at = APPJS.indexOf("async function startRec");
      const body = at >= 0 ? APPJS.slice(at, at + 1200) : "";
      const iGuard = body.indexOf("input.value.trim()) return");
      const iPrev = body.indexOf("e.preventDefault()");
      ok(r, at >= 0 && iGuard >= 0 && iPrev > iGuard,
         "发送键：preventDefault 排在「有字就发送」之后（否则手机上发不出去）");
    }
    /* ② 位置功能整块删干净（用户说「没有实际作用」）。
       只删按钮、留着 sendLocation 函数，等于留一条以后会被谁接回去的路。 */
    ok(r, APPJS.indexOf("function sendLocation") < 0, "app.js 里没有残留的 sendLocation");
    ok(r, APPJS.indexOf('act === "loc"') < 0, "app.js 里没有「发位置」的分支");
    /* 2026-12-04：call 分支回来了，但指向的是通话态（跟小智语音聊天），
       不是替老人拨号。判据盯住落点，不盯键名 —— 盯键名会把正常功能一起判死。 */
    ok(r, APPJS.indexOf('phone.html?talk=1') >= 0,
       "「打电话」跳 phone.html?talk=1（跟小智说话，不是拨号）");
    /* ③ 发图必须真去认字，不许只回一句「收着了」 */
    ok(r, APPJS.indexOf("/api/v2/ocr") >= 0, "发图走 /api/v2/ocr 认字");
    ok(r, APPJS.indexOf("照片我收着了") < 0, "不再有「照片我收着了」这种空回话");
    ok(r, /code === 501/.test(APPJS), "认字没开通时给 501 那句实话（不假装看懂）");

    /* ③.5 提醒设置页（2026-12-12 用户真机反馈四条；
       2026-12-15 按系统闹钟编辑页重做：标题改「提醒设置」、右上角换小包、
       提醒方式分消息提醒 / 闹铃提醒、新建与修改统一成一个弹层）。
       ① 输入框那颗加号没有菜单可开 —— 这页不建加号（more:false）。
       ② 大时间 / 「时间」那一行点一下展开滚轮（24 格 / 60 格，能定到分钟）。
       ③ 关掉弹层要把上一次的解析清掉，否则「输入框空着、底下挂着上一句」。
       ④ 解析不出事时从原话剥时间词兜底，留下他真要去办的那件事。 */
    ok(r, /<h1>提醒设置<\/h1>/.test(MEMO) && /<h3>提醒设置<\/h3>/.test(MEMO),
       "页面标题与弹层顶栏都叫「提醒设置」");
    ok(r, /class="rmascot"[^>]*>[\s\S]{0,80}data-ic="elf"/.test(MEMO),
       "右上角换成小包形象（elf 图标，不再用飞机）");
    ok(r, /class="rhero"/.test(MEMO) && /id="pBig"/.test(MEMO) && /id="pSub"/.test(MEMO),
       "顶上是一块很大的时间（跟着滚轮实时变）");
    ok(r, /<input[^>]*id="pWhat"[^>]*type="text"[^>]*maxlength="16"/.test(MEMO),
       "「标题」是能直接改的输入框（不再是一行只读字）");
    ok(r, /id="pMode"[^>]*role="radiogroup"/.test(MEMO)
       && /data-mode="msg"[^>]*>消息提醒</.test(MEMO)
       && /data-mode="alarm"[^>]*>闹铃提醒</.test(MEMO),
       "「提醒」一栏两个选项：消息提醒 / 闹铃提醒");
    ok(r, /msg:\s*"[^"]*不响/.test(MEMO) && /alarm:\s*"[^"]*响铃/.test(MEMO),
       "两种方式各有一句人话解释（一个不打扰，一个会响铃）");
    ok(r, /id="pVib"[^>]*role="switch"/.test(MEMO) && /id="pRepeat"[^>]*role="switch"/.test(MEMO),
       "「震动」「重复」都是真能拨的开关（role=switch）");
    /* 2026-12-15 用户：「内容全删，只保留右下角加号按键，当没有设置提醒时，
       显示一行『点击右下角设置提醒』」—— 大横幅与长段说明都撤了。 */
    ok(r, /id="addFab"[^>]*aria-label="手动加一条提醒"/.test(MEMO)
       && !/id="addBig"/.test(MEMO) && !/class="bigsay"/.test(MEMO),
       "主页只留右下角「＋」一条入口（说一句大横幅已删）");
    ok(r, /id="emptyHint"[^>]*>点击右下角设置提醒</.test(MEMO)
       && /\.ehint\[hidden\]\s*\{\s*display:\s*none/.test(MEMO),
       "没有提醒时那行「点击右下角设置提醒」在，且能藏起来");
    ok(r, /class="rfoot"/.test(MEMO) && /\.rfoot\s*\{[^}]*flex:\s*0 0 auto/.test(MEMO)
       && /\.rbody\s*\{[^}]*overflow-y:\s*auto/.test(MEMO),
       "「存下」固定在弹层底部（内容再长也够得着）");
    ok(r, /more:\s*false/.test(MEMO), "提醒设置页输入框不建加号（more:false）");
    ok(r, /<button[^>]*id="pWhen"[^>]*type="button"|<button[^>]*type="button"[^>]*id="pWhen"/.test(MEMO),
       "大时间是能点的按钮，点开滚轮");
    ok(r, /id="pBox"[\s\S]{0,40}hidden/.test(MEMO),
       "滚轮平时收着（点时间才展开，不挤满一屏）");
    ok(r, /id="pBox"/.test(MEMO) && /id="pDays"[\s\S]{0,300}data-off="0"/.test(MEMO),
       "新建里能选「哪天」（今天/明天/后天）");
    ok(r, /id="pRollH"/.test(MEMO) && /id="pRollM"/.test(MEMO) && /class="wclock"/.test(MEMO),
       "时间做成两个滚轮（几点 / 几分），不是几个现成时点");
    ok(r, /fill\(hourCol, 24/.test(MEMO) && /fill\(minCol, 60/.test(MEMO),
       "时 24 格、分 60 格都填满（能拨到任意一分钟）");
    ok(r, /scroll-snap-type:\s*y mandatory/.test(MEMO),
       "滚轮按格停（不落在半个数上，滑停哪格就是哪格）");
    ok(r, /data-tune="m\+5"/.test(MEMO) && /data-tune="h\+1"/.test(MEMO),
       "有「±1 小时 / ±5 分」微调（老人拖滚轮一滑就过半小时）");
    ok(r, /function makePicker/.test(MEMO) && (MEMO.match(/makePicker\(/g) || []).length === 2
       && /var PICK = makePicker\("p", syncHero\);/.test(MEMO),
       "新建与修改共用同一个滚轮选择器（只建一个，不搞两套标准）");
    ok(r, !/id="sheetEdit"/.test(MEMO) && !/id="eRollH"/.test(MEMO) && !/EPICK/.test(MEMO),
       "旧「改时间」第二个弹层已删干净（不再各写一套）");
    ok(r, /pWhen"\)\.addEventListener\("click"[\s\S]{0,80}toggleBox/.test(MEMO)
       && !/pTimeBtn/.test(MEMO) && !/rtimebtn/.test(MEMO),
       "点大时间展开同一套滚轮（与大时间重复的「时间」行已删）");
    ok(r, /id="pTapText"[\s\S]{0,60}点这里改时间/.test(MEMO)
       && /willOpen \? "收起时间滚轮" : "点这里改时间"/.test(MEMO),
       "大时间下面是看得出的「点这里改时间」胶囊，展开后变成「收起时间滚轮」");
    ok(r, /id="addSave"[^>]*disabled/.test(MEMO) && /function syncSave/.test(MEMO),
       "没写标题时「存下」是灰的（不许存一条空提醒）");
    ok(r, /function showMsg/.test(MEMO) && /function showAlarm/.test(MEMO)
       && /m\.mode === "alarm"/.test(MEMO) && /m\.mode !== "alarm"/.test(MEMO),
       "到点按提醒方式分流：闹铃走闹钟、其余走消息条");
    ok(r, /\.msgbar\.on\s*\{\s*display:\s*flex/.test(MEMO) && /\.alarmpop\.on\s*\{\s*display:\s*grid/.test(MEMO),
       "两种到点提示都真能显示（.on 顶掉默认 display:none）");
    ok(r, /AudioContext/.test(MEMO) && /navigator\.vibrate/.test(MEMO),
       "闹铃用真的 Web Audio 响铃 + 震动（不是只弹个字）");
    ok(r, /120000/.test(MEMO) && /clearTimeout\(msgTimer\)/.test(MEMO),
       "消息提醒两分钟自己收（不缠着老人）");
    ok(r, /while \(n <= now\) n \+= 86400000/.test(MEMO),
       "每天重复：响过之后顺到下一个 24 小时");
    ok(r, /setInterval\(tick, 15000\)/.test(MEMO),
       "到点检查每 15 秒跑一次");
    ok(r, /网页版要把这一页开着/.test(MEMO),
       "弹层底下写明「网页版这一页开着才提醒得到」（不瞒着）");
    ok(r, /var DIA = \[/.test(MEMO) && /明头晚/.test(MEMO) && /明日头/.test(MEMO),
       "方言表在（明头晚 → 明天晚上；明日头 → 明天）");
    /* 2026-12-14 截图那句「明日头那凌晨五点喊我起床」被存成今天下午五点。
       两个成因各一条断言：哪天（方言）+ 时段（凌晨）。 */
    ok(r, /part = "night"/.test(MEMO) && /凌晨\|后半夜\|半夜/.test(MEMO),
       "「凌晨」「半夜」单立一类（原来被算成下午，5 点变 17 点）");
    ok(r, /ts <= Date\.now\(\)/.test(MEMO),
       "过去的点不许默默存下（存了永远不响，他还以为提醒过了）");
    ok(r, /id === "sheetAdd"\)\s*resetAdd\(\)/.test(MEMO) && /addCancel[\s\S]{0,120}resetAdd\(\)/.test(MEMO),
       "关掉新建弹层（按钮与点空白两条路）都会清掉上一次的解析");
    ok(r, /提醒我一下\|提醒我\|提醒一下\|提醒/.test(MEMO),
       "解析不出事时从原话剥时间词兜底（不再一律「提醒您一件事」）");
    ok(r, /一二三四五六七八九十两/.test(MEMO),
       "兜底认得中文数字的「八点」（只写 \\d 会漏掉老人最常用的说法）");
    ok(r, /\[要我去说请那\]/.test(MEMO),
       "兜底把句首那个「说」「那」也剥掉（「说」是说话的动作，不是他要办的事）");

    /* ③.5.b 真从界面走一遍截图里那句话（2026-12-12）。
       上面几条只证明源码里写着那几段正则 —— 写着不等于剥得对：
       「八点」漏在中文数字上、「说」漏在句首，就是两条正则各自都对、合起来不对。
       所以把话打进输入框、点发送，看「事」那一格落下的是啥。 */
    await run("memo.html", async (doc, win, r) => {
      const inp = doc.querySelector("#composer input, #composer textarea");
      ok(r, !!inp, "提醒设置页的输入框挂上了（不是空壳）");
      if (!inp) return;
      /* 空状态（2026-12-15 用户要求）：卡片、说明长文、大横幅全删，
         只留一行「点击右下角设置提醒」和右下角那颗＋。 */
      ok(r, doc.getElementById("emptyHint").hidden === false
         && doc.getElementById("emptyHint").textContent.trim() === "点击右下角设置提醒",
         "没有提醒时只显示一行「点击右下角设置提醒」");
      ok(r, doc.querySelectorAll("#upcoming .card").length === 0
         && doc.querySelectorAll("#past .card").length === 0
         && doc.querySelectorAll(".bigsay, .mfoot").length === 0,
         "空状态没有卡片、没有长段说明、没有大横幅（内容全删）");
      ok(r, doc.getElementById("upTitle").hidden === true
         && doc.getElementById("pastTitle").hidden === true,
         "没有提醒时不挂「我记着的 / 已经提醒过的」两个标题");
      ok(r, doc.getElementById("addBig") === null && doc.getElementById("pTimeBtn") === null,
         "主页大横幅与弹层里重复的「时间」行都已删");
      doc.getElementById("addFab").click();
      await wait(20);
      ok(r, doc.getElementById("sheetAdd").classList.contains("on"),
         "点右下角「＋」弹出提醒设置");
      ok(r, doc.getElementById("pTapText").textContent === "点这里改时间",
         "弹层里大时间下面是「点这里改时间」");
      async function say(t) {
        inp.value = t;
        inp.dispatchEvent(new win.Event("input", { bubbles: true }));
        await wait(30);
        doc.querySelector("#composer .vbtn").click();
        await wait(60);
        return {
          what: doc.getElementById("pWhat").value,
          big: doc.getElementById("pBig").textContent,
          sub: doc.getElementById("pSub").textContent,
          prev: doc.getElementById("pPrev").textContent
        };
      }
      const a = await say("说明天早上八点提醒我吃脑白金");
      ok(r, a.what === "吃脑白金", "「吃脑白金」记成这件事，不是「提醒您一件事」（实：" + a.what + "）");
      ok(r, /明天/.test(a.sub) && /早上/.test(a.sub) && a.big === "08:00",
         "时间认成「明天 早上 8:00」（实：" + a.sub + " " + a.big + "）");

      /* 用户截图里那句真话：「明头晚九点要吃补剂」被记成「今天 早上 8:00」。
         三处全错（哪天 / 哪个时段 / 整点）—— 这一句是方言那件事的验收句。 */
      const b = await say("明头晚九点要吃补剂");
      ok(r, b.what === "吃补剂", "方言句的「事」剩下「吃补剂」（实：" + b.what + "）");
      ok(r, /明天/.test(b.sub) && /晚上/.test(b.sub) && b.big === "21:00",
         "「明头晚九点」= 明天晚上 9:00（实：" + b.sub + " " + b.big + "）");

      /* 用户截图里的原话（2026-12-14）：「明日头那凌晨五点喊我起床」。 */
      const b2 = await say("明日头那凌晨五点喊我起床");
      ok(r, /明天/.test(b2.sub) && /早上/.test(b2.sub) && b2.big === "05:00",
         "「明日头那凌晨五点」= 明天早上 5:00（实：" + b2.sub + " " + b2.big + "）");
      ok(r, b2.what === "喊我起床", "这件事记成「喊我起床」（实：" + b2.what + "）");

      /* 分钟：老人会说「三点半」。只认整点的话，这一句会变成 15:00。 */
      const c = await say("明天下午三点半交水费");
      ok(r, /下午/.test(c.sub) && c.big === "15:30",
         "「三点半」到分钟（下午 3:30，实：" + c.sub + " " + c.big + "）");
      ok(r, c.what === "交水费", "这件事记成「交水费」（实：" + c.what + "）");

      /* 滚轮平时收着，点大时间才展开 —— 不然一屏全是轮子。 */
      ok(r, doc.getElementById("pBox").hidden === true,
         "没点时间时滚轮收着（不挤满一屏）");
      doc.getElementById("pWhen").click();
      await wait(20);
      ok(r, doc.getElementById("pBox").hidden === false
         && doc.getElementById("pWhen").getAttribute("aria-expanded") === "true"
         && doc.getElementById("pTapText").textContent === "收起时间滚轮",
         "点大时间，滚轮展开（aria-expanded 与胶囊文案同步）");
      ok(r, doc.querySelectorAll("#pRollH button[data-v]").length === 24
         && doc.querySelectorAll("#pRollM button[data-v]").length === 60,
         "滚轮 24 格 / 60 格都真在页面上");
      doc.querySelector('#pDays button[data-off="2"]').click();
      await wait(20);
      ok(r, /后天/.test(doc.getElementById("pSub").textContent),
         "点「后天」大时间下面变后天（实：" + doc.getElementById("pSub").textContent + "）");
      doc.querySelector('#pRollH button[data-v="7"]').click();
      doc.querySelector('#pRollM button[data-v="45"]').click();
      await wait(30);
      ok(r, doc.getElementById("pBig").textContent === "07:45"
         && /7:45/.test(doc.getElementById("pPrev").textContent),
         "轮子点到 7 点 45 分，大时间与预览都是 7:45（实：" + doc.getElementById("pBig").textContent + "）");
      ok(r, doc.querySelector('#pRollM button[data-v="45"]').getAttribute("aria-selected") === "true",
         "选中的那一格自己标出来（aria-selected，不靠颜色）");
      doc.querySelector('#pTune button[data-tune="m+5"]').click();
      await wait(20);
      ok(r, doc.getElementById("pBig").textContent === "07:50"
         && /7:50/.test(doc.getElementById("pPrev").textContent),
         "再按一下「+5 分」是 7:50（微调真在动，实：" + doc.getElementById("pBig").textContent + "）");

      /* 提醒方式 / 震动 / 重复 / 标题：逐项真改，存下来的就是改过的。 */
      const whatEl = doc.getElementById("pWhat");
      whatEl.value = "吃药";
      whatEl.dispatchEvent(new win.Event("input", { bubbles: true }));
      await wait(20);
      ok(r, doc.getElementById("addSave").disabled === false,
         "标题一有字，「存下」就亮了");
      doc.querySelector('#pMode button[data-mode="alarm"]').click();
      await wait(10);
      ok(r, doc.querySelector('#pMode button[data-mode="alarm"]').getAttribute("aria-checked") === "true"
         && doc.querySelector('#pMode button[data-mode="msg"]').getAttribute("aria-checked") === "false"
         && /响铃/.test(doc.getElementById("pModeHint").textContent),
         "切到「闹铃提醒」：选中态和说明字都跟着变");
      doc.getElementById("pRepeat").click();
      await wait(10);
      ok(r, doc.getElementById("pRepeat").getAttribute("aria-checked") === "true"
         && /^每天/.test(doc.getElementById("pSub").textContent),
         "打开「重复」：大时间下面写上「每天」");
      doc.getElementById("pVib").click();
      await wait(10);
      ok(r, doc.getElementById("pVib").getAttribute("aria-checked") === "false",
         "「震动」能关");
      doc.getElementById("addSave").click();
      await wait(40);
      const saved = JSON.parse(win.localStorage.getItem("ylzs_memos") || "[]");
      const last = saved[saved.length - 1] || {};
      ok(r, saved.length === 1 && last.what === "吃药" && last.mode === "alarm"
         && last.vibrate === false && last.repeat === true && last.ts > Date.now(),
         "存下的就是改过的：标题 / 闹铃 / 不震动 / 每天重复（实：" + JSON.stringify(last) + "）");
      ok(r, !doc.getElementById("sheetAdd").classList.contains("on"),
         "存完弹层自己收起");
      const upCards = [...doc.querySelectorAll("#upcoming .card")];
      ok(r, upCards.length === 1 && upCards[0].querySelector(".what").textContent === "吃药"
         && upCards[0].querySelector(".tag").textContent === "闹铃",
         "列表里出现这条，并标了「闹铃」");
      ok(r, /每天重复/.test(upCards[0].textContent), "每天重复的那条在卡上写明");
      ok(r, doc.getElementById("emptyHint").hidden === true
         && doc.getElementById("upTitle").hidden === false,
         "有提醒后，那行提示收起、列表标题露出来");

      /* 再点「＋」重开：上一条不许残留（空标题、「存下」灰着）。 */
      doc.getElementById("addFab").click();
      await wait(150);
      ok(r, doc.getElementById("pWhat").value === ""
         && doc.getElementById("addSave").disabled === true
         && doc.querySelector('#pMode button[data-mode="msg"]').getAttribute("aria-checked") === "true",
         "再打开是干净的（不残留上一条，默认消息提醒）");
      doc.getElementById("addCancel").click();
      await wait(20);

      /* 点「改」走同一个弹层：带着这一条的值回来，改完存回去不许多出一条。 */
      upCards[0].querySelector(".ops button").click();
      await wait(20);
      ok(r, doc.getElementById("sheetAdd").classList.contains("on")
         && doc.getElementById("pWhat").value === "吃药"
         && doc.querySelector('#pMode button[data-mode="alarm"]').getAttribute("aria-checked") === "true",
         "点「改」打开的是同一个弹层，值都带回来了");
      whatEl.value = "量血压";
      whatEl.dispatchEvent(new win.Event("input", { bubbles: true }));
      doc.getElementById("addSave").click();
      await wait(40);
      const saved2 = JSON.parse(win.localStorage.getItem("ylzs_memos") || "[]");
      ok(r, saved2.length === 1 && saved2[0].what === "量血压",
         "改完还是这一条（不许多出一条，实：" + saved2.length + " 条）");
    });

    /* ③.5.c 到点真分流（2026-12-15）：
       消息提醒只留顶条、不弹闹钟；闹铃提醒全屏弹、按「知道了」才收。 */
    {
      const t1 = Date.now() - 60000;
      const MsgSeed = { ylzs_memos: JSON.stringify([
        { id: 1, ts: t1, what: "取快递", detail: "", mode: "msg", vibrate: true, repeat: false, on: true }
      ]) };
      await run("memo.html", async (doc, win, r) => {
        ok(r, doc.getElementById("msgBar").classList.contains("on"),
           "到点的消息提醒：顶上出现一条（.msgbar.on）");
        ok(r, !doc.getElementById("alarmPop").classList.contains("on"),
           "消息提醒不弹闹钟、不响");
        ok(r, /取快递/.test(doc.getElementById("msgBarText").textContent),
           "消息条写着要办的事（实：" + doc.getElementById("msgBarText").textContent + "）");
        ok(r, doc.querySelector("#past .card .tag").textContent === "已提醒",
           "响过的落进「已经提醒过的」，并标了「已提醒」");
        doc.getElementById("msgBarX").click();
        ok(r, !doc.getElementById("msgBar").classList.contains("on"),
           "点「知道了」消息条收起");
      }, undefined, MsgSeed);

      const dA = new Date();
      dA.setDate(dA.getDate() - 1);
      dA.setHours(8, 0, 0, 0);
      const AlarmSeed = { ylzs_memos: JSON.stringify([
        { id: 2, ts: dA.getTime(), what: "吃药", detail: "", mode: "alarm", vibrate: false, repeat: false, on: true }
      ]) };
      await run("memo.html", async (doc, win, r) => {
        ok(r, doc.getElementById("alarmPop").classList.contains("on"),
           "到点的闹铃提醒：全屏闹钟弹出来（.alarmpop.on）");
        ok(r, doc.getElementById("alarmTime").textContent === "08:00"
           && doc.getElementById("alarmTitle").textContent === "吃药",
           "闹钟上写着时间与事情（实：" + doc.getElementById("alarmTime").textContent + " " + doc.getElementById("alarmTitle").textContent + "）");
        ok(r, !doc.getElementById("msgBar").classList.contains("on"),
           "闹铃不混走消息条（两种提醒方式确实不一样）");
        doc.getElementById("alarmStop").click();
        ok(r, !doc.getElementById("alarmPop").classList.contains("on"),
           "按「知道了，不响了」才收起来");
      }, undefined, AlarmSeed);
    }

    /* ③.6 开场功能卡片（2026-12-12 两轮）
       第一轮：真机截图第 3 行被输入行切一半 → 底部留白 26px + 滚四次。
       第二轮：用户换桌面网页版看，原话「功能区域是不止三个？那需要给功能区域
               做出滑动功能，现在无法滑动」—— 一屏装不下五行时，只靠整页滚
               永远是「滚到顶看头两行、滚到底看尾三行」。
       所以判据从「滚到底」改成「这块自己能滑」：限高 + 内部滚动 + 提示 + 卡顶对齐。 */
    ok(r, /\.msgs\s*\{[^}]*padding-bottom:\s*(2\d|[3-9]\d)px/.test(CHATSRC),
       "对话区底部留白 ≥20px（否则最后一行被输入行切掉）");
    {
      const ACCSS = stripCmt(fs.readFileSync(path.join(ROOT, "assets/app.css"), "utf8"));
      ok(r, /\.fcard \.fbody\s*\{[^}]*overflow-y:\s*auto/.test(ACCSS),
         "功能区域自己能滑（overflow-y:auto），不只靠整页滚");
      ok(r, /\.fcard \.fbody\s*\{[^}]*overscroll-behavior:\s*contain/.test(ACCSS),
         "滑到卡片尽头不把整页一起带走");
      ok(r, /\.fcard\.cut \.fhint\s*\{[^}]*display:\s*block/.test(ACCSS),
         "滑得动时才挂「往下滑，还有」的提示（滑不动就不挂）");
      ok(r, /function jumpTop\(/.test(APPJS) && /jumpTop\(3\)/.test(APPJS),
         "插进来先把卡片头顶到可见区（只滚到底看见的是尾三行）");
      ok(r, /msgs\.clientHeight \* 0\.62/.test(APPJS),
         "限高按对话区实际高度算（写死会在另一种屏幕上再切一次）");
      ok(r, /addEventListener\("resize", recalc\)/.test(APPJS),
         "窗口大小变了重算一次（桌面拖窗口后不会变成「装不下也滑不动」）");
      ok(r, /fhint", "↓ 往下滑，还有"/.test(APPJS),
         "提示写的是「往下滑，还有」这种人话");
    }

    /* ③.7 网页浮层不许冒充系统小窗（2026-12-12 用户：「这个不是小窗啊」）
       浏览器不给浮在别的应用上的权限，那是鸿蒙原生端的画中画。
       所以必须**事先**告诉老人「退了就跟不过去」，不能等他发现才明白。 */
    ok(r, APPJS.indexOf("退了我就跟不过去了") >= 0,
       "网页浮层明说「退出这页就没了」（不冒充系统小窗）");

    /* ②.5 麦克风（2026-11-28）：https 之后手机才给麦克风，但**老人会点错**。
       浏览器拒绝过一次就不再弹授权框，所以「拒绝之后去哪儿改回来」必须写在提示里 ——
       原来那句「您在手机上允许一下再试」等于没说，他找不到那个开关。 */
    ok(r, APPJS.indexOf("能不能用麦克风") >= 0,
       "第一次用话筒前先说「手机会问、点允许」");
    ok(r, APPJS.indexOf("点地址栏左边的锁") >= 0,
       "麦克风被拒后给出「点地址栏的锁改回来」的出路");
    ok(r, APPJS.indexOf("您在手机上允许一下再试") < 0,
       "旧那句「允许一下再试」已删（说了等于没说）");

    /* ③.5 发图链路四道加固（2026-11-25，全是「静默失败」一类）。
       老人发截图没反应，最难受的地方是他不知道哪一步不对：
       图没发出去？图糊了？还是我们装看不见？所以这四条一条都不能少。 */
    {
      const at = APPJS.indexOf("function shrink");
      const body = at >= 0 ? APPJS.slice(at, at + 1800) : "";
      ok(r, at >= 0 && /MAXPX/.test(body),
         "发图前按总像素封顶（长截图不会静默变空白）");
      ok(r, body.indexOf('"data:,"') >= 0,
         "把 toDataURL 的 \"data:,\" 当失败处理（判空抓不到它）");
      ok(r, body.indexOf("fillRect") >= 0,
         "透明 PNG 先铺白底（否则转 jpeg 成黑底，一个字认不出）");
      ok(r, APPJS.indexOf("HEIC") >= 0, "解不开的图说清是 HEIC，让他改用截图");
      ok(r, APPJS.indexOf("addPhoto(file)") >= 0, "从「文件」选到图片也走认字这条路");
      // 2026-12-01：文案从「图上的字」改成「图里的字」，断言跟着改。
      // 同一处补一条新断言 —— 用户明确要求「必须告诉用户只提取文字、不浏览图片」，
      // 这句话是产品边界，不能哪天被顺手删掉。
      ok(r, APPJS.indexOf("图里的字我认出来了") >= 0, "认出的字摆出来给人核对");
      ok(r, APPJS.indexOf("我只会认字，看不懂画面") >= 0,
         "明说了「只认字、不认画」（发图前和发图后都要说到）");
    }

    /* ③.6 小包页一屏装下（2026-11-25 用户实测「这个页面过长」）。
       实测数：视口 560 时原来要多划 130px，700 以上本来就装得下。
       判据不是「看着差不多」，是两档矮屏媒体查询还在不在 + 今天那一行会不会被压没。 */
    {
      const ELF = stripCmt(fs.readFileSync(path.join(ROOT, "elf.html"), "utf8"));
      ok(r, /@media \(max-height:\s*700px\)/.test(ELF),
         "小包页有矮屏收口（max-height:700px）");
      ok(r, /@media \(max-height:\s*560px\)/.test(ELF),
         "更矮一档也收（max-height:560px）");
      ok(r, ELF.indexOf(".imeline { display: none; }") >= 0,
         "矮屏收起那句输入提示（一行 20px 也是钱）");
      const CSS = stripCmt(fs.readFileSync(path.join(ROOT, "assets/app.css"), "utf8"));
      ok(r, /#todayhost\s*\{[^}]*flex:\s*0 0 auto/.test(CSS),
         "「今天的事」不会被弹性压成 0 高（矮屏上整条消失）");
    }

    // ② 健康页的数必须是从本机聊天记录里真抽的，不许写死一张表
    ok(r, HEALTH.indexOf("ylzs_log") >= 0, "健康页从本机聊天记录取数（ylzs_log）");
    ok(r, HEALTH.indexOf("function pairOf") >= 0, "健康页有血压抽取函数");
    ok(r, !/var DATA = \[\s*\{ d:/.test(HEALTH), "健康页没有写死的 DATA 数组");
    ok(r, HEALTH.indexOf("还没量过") >= 0, "健康页有「还没量过」的空状态");
    ok(r, HEALTH.indexOf("vitals.py") < 0, "健康页不再宣称一个不存在的 vitals.py");
    /* 2026-12-15：静态里原来写死「这周您记了 12 次血压，有 3 次数偏高」，
       脚本还没跑完的半拍，一次都没量过的人也会先看见这张假结论。
       现在静置态只有一句「正在看这周的记录…」，真结论由脚本算出来再填。 */
    /* 注释里记着「原来写死 12 次」是考古笔记，不是页面内容 —— 先剥 HTML 注释。 */
    const healthRaw = fs.readFileSync(path.join(ROOT, "health.html"), "utf8")
      .replace(/<!--[\s\S]*?-->/g, "");
    ok(r, healthRaw.indexOf("这周您记了 12 次血压") < 0,
       "健康报告静态里没有写死的 12 次血压（取数前不闪假结论）");
    ok(r, /id="conclusion"[^>]*>正在看这周的记录/.test(HEALTH),
       "健康报告取数前只写「正在看这周的记录…」");
    {
      /* 2026-12-15：详情页静置态（取数前）不许写死示例帖。
         用户截图里那行「楼上半夜老有动静 / 谁知道该找谁说？ / 回应 3」
         就是静态 HTML —— 原文里带着注释，这里只看 <body> 之后的真实节点。 */
      const postRaw = fs.readFileSync(path.join(ROOT, "post.html"), "utf8");
      const bodyOnly = postRaw.slice(postRaw.indexOf("<body")).replace(/<!--[\s\S]*?-->/g, "");
      ok(r, bodyOnly.indexOf("楼上半夜老有动静") < 0 && bodyOnly.indexOf("谁知道该找谁说") < 0,
         "详情页静态里没有写死的示例帖（留着就会在取数前闪出来）");
      ok(r, /id="loading"[^>]*>正在取这一条/.test(bodyOnly),
         "详情页取数前只显示「正在取这一条」");
    }

    // ③ 备忘页不许第一次打开就灌示例记录 —— 老人会当成自己记的
    ok(r, MEMO.indexOf("function seed") < 0, "备忘页不播撒示例记录");
    results.push(r);
  }

  /* ── 社区页：点赞得是真能点的（2026-12-04 晚）──────────────
     起因：老人问「怎么给邻居点个赞」，页面上只有一个数字，点不动。
     话术可以说「就在那条底下」，可手指按上去什么也不发生 ——
     比做不到更糟的是假装做得到。

     走**联得上**那条路（mock 回 up_count=42）：断言最后显示的是 42，
     不是本地 +1 出来的数 —— 只有这样才能证明它真的把服务端那个数当准，
     而不是自己在前面偷偷加一票（后端 up_count 里已经含「我」这一票）。

     顺手截下请求体：`viewer` 不许是「我」。后端按 viewer 去重，
     人人都叫「我」就等于全站共用一个赞 —— 第一位赞过之后，
     后面每位老人点下去都返回 already，数字再也不动。 */
  /* 一条假帖，两个用途：验点赞，验「点了失败要退回去」。
     演示帖删掉以后（2026-12-10），这一页没有网只有空态，
     点赞这两组就都失去了样本，所以自己喂一条。 */
  const ONE_POST = {
    notice: "",
    latest: [{
      id: 1, nickname: "王秀英", name: "王秀英", kind: "chat",
      text: "楼上半夜老有动静，谁知道该找谁说？",
      view_count: 37, view: 37, up_count: 41, up: 41, reply_count: 3, reply: 3,
      hours: 2, review_status: "ok", pic_count: 0,
    }],
    hot: [],
    pending: [],
  };
  const isFeed = (u) => String(u).indexOf("/api/v2/feed") >= 0;

  /* ── 社区列表里的配图（2026-12-12）──────────────────────────
     用户真机：发帖带了图，回社区看见的还是纯文字卡，于是以为没发上去。
     三种情况都要分开验，不能拿一种当全测过：
       ① 带 thumb 的 → 卡上真出现 <img>，src 就是那张小图；
       ② 老帖子只有 pic_count、没有 thumb → 出一条「图 N · 点开看」；
       ③ 没图的 → 卡上不许留空框（pthumb 一个都不该有）。 */
  const FEED_PICS = {
    notice: "",
    latest: [
      { id: 11, nickname: "我", name: "我", kind: "chat", text: "通过\n听音乐",
        view_count: 0, up_count: 0, reply_count: 0, hours: 0.1,
        review_status: "ok", pic_count: 2,
        thumb: "data:image/jpeg;base64,/9j/AAAA" },
      { id: 12, nickname: "刘凤", name: "刘凤", kind: "chat", text: "昨天去社区医院拿药",
        view_count: 0, up_count: 0, reply_count: 0, hours: 20,
        review_status: "ok", pic_count: 2, thumb: "" },
      { id: 13, nickname: "王秀英", name: "王秀英", kind: "chat", text: "楼上半夜老有动静",
        view_count: 0, up_count: 0, reply_count: 0, hours: 30,
        review_status: "ok", pic_count: 0, thumb: "" },
      /* 求助帖两种状态（2026-12-13）：一条还等着人帮，一条发帖人自己标了已解决 */
      { id: 14, nickname: "张国强", name: "张国强", kind: "help", text: "家里灯泡坏了",
        view_count: 3, up_count: 1, reply_count: 0, hours: 6,
        review_status: "ok", pic_count: 0, thumb: "", solved: false },
      { id: 15, nickname: "孙德海", name: "孙德海", kind: "help", text: "谁会弄手机上的健康码",
        view_count: 19, up_count: 2, reply_count: 4, hours: 30,
        review_status: "ok", pic_count: 0, thumb: "", solved: true },
      /* 标题/正文两栏（2026-12-14）。用户原话：「帖子标题单开一栏，
         帖子内容字号需要小一点」「内容预览超过五行要折叠，点进去看完整」。
         三条样本各走一条路：
           16 带换行、正文很长 —— 必须切成标题+正文，并且挂「点开看全文」；
           17 一句话、无标点 —— 整句当标题，没有正文栏，也不该有那句提示；
           18 一整段没有换行也没有标点 —— 只能进正文栏（不许整段当标题，
              那就是用户截图里那堵 28px 的墙）。 */
      { id: 16, nickname: "赵秀兰", name: "赵秀兰", kind: "chat",
        text: "失物寻找 我的钥匙在牛街到什刹海的路上掉了\n"
            + "钥匙圈上有个小兔子挂件，如图，方便的话请私聊我，非常感谢！"
            + "我每天早上都在那一带遛弯，昨天下午四点多从牛街口往南走，"
            + "走到什刹海西门才发现兜里空了，回头找了两趟也没找见。"
            + "谁要是看见了，麻烦跟社区说一声，我姓赵。",
        view_count: 8, up_count: 1, reply_count: 0, hours: 3,
        review_status: "ok", pic_count: 0, thumb: "" },
      { id: 17, nickname: "刘凤", name: "刘凤", kind: "chat", text: "楼下小卖部今天不开门了",
        view_count: 5, up_count: 0, reply_count: 0, hours: 5,
        review_status: "ok", pic_count: 0, thumb: "" },
      { id: 18, nickname: "孙德海", name: "孙德海", kind: "chat",
        text: "这几天院里那棵树上的柿子熟了掉了一地走路的时候得留神别踩上滑倒了"
            + "我昨天就差点摔一跤多亏旁边有人扶了一把大家出门都慢点特别是下雨天",
        view_count: 6, up_count: 0, reply_count: 0, hours: 8,
        review_status: "ok", pic_count: 0, thumb: "" },
      /* 19 是用户截图那条的原话：没有换行，逗号在 22 个字之后。
         旧版按 18 字上限切不动，整段变成 28px 标题 —— 就是那张截图。
         新版上限 30 字，必须切成「失物寻找…掉了」+「请问有没有人捡到呢…」。 */
      { id: 19, nickname: "意义", name: "意义", kind: "chat",
        text: "失物寻找 我的钥匙在牛街到什刹海的路上掉了，请问有没有人捡到呢？"
            + "钥匙圈上有个小兔子挂件，如图，方便的话请私聊我，非常感谢！",
        view_count: 12, up_count: 0, reply_count: 0, hours: 1,
        review_status: "ok", pic_count: 0, thumb: "" },
    ],
    hot: [],
    pending: [],
  };
  await run("community.html", async (doc, win, r) => {
    await wait(600);
    const imgs = [...doc.querySelectorAll(".pcard .pthumb")].filter((n) => n.tagName === "IMG");
    ok(r, imgs.length === 1, "带 thumb 的那条画出了缩略图（共 " + imgs.length + " 张）");
    ok(r, !!imgs[0] && /^data:image\//.test(imgs[0].getAttribute("src") || ""),
       "缩略图的 src 是那张小图（data:image/…）");
    const ph = [...doc.querySelectorAll(".pcard .pthumb.ph")].map((n) => n.textContent);
    ok(r, ph.length === 1 && /图 2/.test(ph[0]),
       "老帖子（只有图、没存小图）写明「" + (ph[0] || "无") + "」");
    /* 多图角标（2026-12-13）：一张图看不出这条有几张，
       点进去才发现还有 —— 老人会以为自己发丢了、再发一遍。 */
    const mu = [...doc.querySelectorAll(".pcard .pmulti")].map((n) => n.textContent.trim());
    ok(r, mu.length === 1 && /共 2 张/.test(mu[0]),
       "多图那条右下角挂「" + (mu[0] || "无") + "」");
    /* 缩略图外层必须带裁剪容器，否则圆角在方形图上不起作用（不美观的根源之一） */
    ok(r, !!doc.querySelector(".pcard .pthumbwrap .pthumb"),
       "缩略图装在 .pthumbwrap 里（圆角与边框靠它裁）");
    /* 没图那条：不许也挂一个空框当装饰 */
    const cards = [...doc.querySelectorAll(".pcard")];
    const noPic = cards.filter((c) => /楼上半夜/.test(c.textContent))[0];
    ok(r, +!!noPic && !noPic.querySelector(".pthumb"),
       "没图的帖子不挂空框");

    /* 求助帖的两种状态（2026-12-13）。「已解决」和「求助」长得一样的话，
       老人扫一眼分不出哪条还缺人搭把手 —— 那这一段就白设了。 */
    const hb = [...doc.querySelectorAll(".pcard .pbadge.help")].map((n) => n.textContent);
    const db2 = [...doc.querySelectorAll(".pcard .pbadge.done")].map((n) => n.textContent);
    ok(r, hb.length === 1 && hb[0] === "求助", "求助帖带「求助」标（实：" + hb.join("/") + "）");
    ok(r, db2.length === 1 && db2[0] === "已解决", "标过解决的带「已解决」标（实：" + db2.join("/") + "）");
    ok(r, !!doc.querySelector('#feedtabs button[data-seg="pending"]')
       && doc.querySelector('#feedtabs button[data-seg="pending"]').textContent.trim() === "求助",
       "那一段现在就叫「求助」（原来叫「还没人帮」，与规则对不上）");

    /* 标题单开一栏、正文小一档（2026-12-14）。
       用户原话：「帖子标题单开一栏，帖子内容字号需要小一点，
       不然不好区分标题和内容」+「内容预览超过五行，多余的折叠」。 */
    const byText = (re) => cards.filter((c) => re.test(c.textContent))[0];
    const longc = byText(/失物寻找/);
    ok(r, !!longc, "长帖在列表里（样本 id 16）");
    const lh = longc && longc.querySelector(".ptitle");
    const lp = longc && longc.querySelector(".ptext");
    ok(r, !!lh && lh.textContent.trim() === "失物寻找 我的钥匙在牛街到什刹海的路上掉了",
       "有换行的帖子，第一行单独成栏当标题（实：" + (lh ? lh.textContent : "无") + "）");
    ok(r, !!lp && lp.textContent.indexOf("失物寻找") < 0 && /钥匙圈上有个小兔子/.test(lp.textContent),
       "正文另起一栏，不再把标题重复一遍");
    ok(r, !!longc && /点开看全文/.test((longc.querySelector(".pmore") || {}).textContent || ""),
       "正文超过五行的那条，明说「点开看全文」（只靠省略号，老人不知道是截了还是就这些）");

    /* 一句话的帖子：整句当标题，没有正文栏，也不该挂那句提示 */
    const shortc = byText(/楼下小卖部今天不开门了/);
    ok(r, !!shortc && !!shortc.querySelector(".ptitle")
       && !shortc.querySelector(".ptext") && !shortc.querySelector(".pmore"),
       "一句话的帖子只有标题栏，不空造正文、不空挂提示");

    /* 一整段没换行也没标点：只能进正文栏，title 不许出现 ——
       否则四十个字全用 28px 铺开，正是用户截图里那堵墙 */
    const wallc = byText(/柿子熟了掉了一地/);
    ok(r, !!wallc && !wallc.querySelector(".ptitle")
       && !!wallc.querySelector(".ptext.plain"),
       "没换行也没标点的长段只进正文栏（整段小字，不带标题）");

    /* 截图那条原话（2026-12-14）：没有换行、逗号在 22 个字之后。
       旧版上限 18 字切不动 → 整段 28px，正是用户截图里那堵墙。
       注意选卡要选对：id 16 也含「失物寻找」，按问句那一句找 id 19。 */
    const shotc = cards.filter((c) => /请问有没有人捡到呢/.test(c.textContent))[0];
    const sh = shotc && shotc.querySelector(".ptitle");
    ok(r, !!sh && sh.textContent.trim() === "失物寻找 我的钥匙在牛街到什刹海的路上掉了",
       "用户截图那条切成了标题（实：" + (sh ? sh.textContent : "无") + "）");
    const sb = shotc && shotc.querySelector(".ptext");
    ok(r, !!sb && /^请问有没有人捡到呢/.test(sb.textContent),
       "正文从问句开始（实：" + (sb ? sb.textContent.slice(0, 12) : "无") + "…）");

    /* 字号真的小一档，靠的是样式而不是文案。
       只断言「有 .ptext 这个类」是自欺 —— 类在但字号没改，
       用户看到的还是分不开。 */
    const ch = fs.readFileSync(path.join(ROOT, "community.html"), "utf8");
    ok(r, /\.ptext\s*\{[^}]*font-size:\s*calc\(var\(--fs-base\)\s*-\s*2px\)/.test(ch),
       "正文用了比 --fs-base 小 2px 的字号");
    ok(r, /\.ptext\s*\{[^}]*line-clamp:\s*5/.test(ch),
       "正文预览锁在五行（原来三行）");
    ok(r, /\.ptitle\s*\{[^}]*font-size:\s*var\(--fs-lg\)/.test(ch),
       "标题仍是 --fs-lg（大小两档才分得开）");
  }, (url) => (isFeed(url)
    ? Promise.resolve({ ok: true, status: 200, json: async () => FEED_PICS })
    : Promise.reject(new Error("no network"))));

  /* ── 社区搜索（2026-12-13 按用户给的参考页重做）─────────────────
     用户原话：「右上角搜索应该有个小搜索框，修改：右上角短搜索框，
     左侧是此放大镜图标，浅色，图标右侧深色小字标着『搜索』」，
     并给了两张搜索页参考图（返回箭头 + 「搜索」标题 + 胶囊框 + 取消 +
     两个页签 + 条目列表；没结果时正中一句「未找到」）。
     这里钉三件事：入口长什么样、搜索页的结构、搜出来的条目说清了什么。 */
  const FEED_S = {
    notice: "",
    latest: [
      { id: 21, nickname: "刘凤", name: "刘凤", kind: "chat", text: "家里梯子断了\n谁家有梯子借我用一下？",
        view_count: 2, up_count: 0, reply_count: 0, hours: 1, review_status: "ok",
        pic_count: 0, thumb: "", circle: "二手闲置", solved: false },
      { id: 22, nickname: "张国强", name: "张国强", kind: "chat", text: "梯子闲着\n我家的梯子平时不用，谁要借拿条来",
        view_count: 30, up_count: 0, reply_count: 0, hours: 10, review_status: "ok",
        pic_count: 0, thumb: "", circle: "", solved: false },
      { id: 23, nickname: "王秀英", name: "王秀英", kind: "help", text: "谁家有酱油\n做红烧肉差一点",
        view_count: 5, up_count: 0, reply_count: 0, hours: 2, review_status: "ok",
        pic_count: 0, thumb: "", solved: false },
    ],
    hot: [],
    pending: [],
  };

  await run("community.html", async (doc, win, r) => {
    /* 入口：浅色放大镜 + 深色小字「搜索」的短胶囊。
       反证一并钉住——原来那颗 emoji 🔍 就是这次要换掉的东西。 */
    const sb = doc.getElementById("searchBtn");
    ok(r, !!sb && sb.classList.contains("searchlead"), "右上角是短胶囊搜索框");
    ok(r, !!sb && !!sb.querySelector('.svgi[data-ic="search"]'), "胶囊左边是放大镜图标");
    ok(r, !!sb && /搜索/.test(sb.textContent), "图标右边写着「搜索」（实「"
       + (sb ? sb.textContent.replace(/\s/g, "") : "无") + "」）");
    ok(r, !!sb && sb.textContent.indexOf("🔍") < 0, "emoji 放大镜已换掉（反证）");
    const tabs = [...doc.querySelectorAll(".tabbar a")];
    ok(r, tabs.length === 3, "底部三个菜单还在（共 " + tabs.length + " 个）");

    await wait(400);
    const listBefore = (doc.getElementById("list") || doc.body).innerHTML;

    /* 点开：整页盖住首页，标题、返回、取消、两个页签都在 */
    sb.click();
    await wait(60);
    const page = doc.getElementById("searchPage");
    ok(r, !!page && page.classList.contains("on"), "点搜索打开整页（不是弹小窗）");
    ok(r, !!page && /搜索/.test(page.querySelector(".stit").textContent),
       "页头写着「搜索」");
    ok(r, !!doc.getElementById("searchBack"), "左上角有返回（回社区）");
    ok(r, !!doc.querySelector(".sline #searchCancel"), "输入框右边有「取消」");
    const stabs = [...doc.querySelectorAll("#stabs button[data-sort]")];
    ok(r, stabs.length === 2 && /最新/.test(stabs[0].textContent)
       && /最多人看/.test(stabs[1].textContent),
       "两个页签是「最新」和「最多人看」（实 " + stabs.map((x) => x.textContent).join("/") + "）");

    /* 没打词时：先给能点的词。他不会打字，这几个词是唯一进得去的门。 */
    const words = [...doc.querySelectorAll(".swords button")].map((b) => b.textContent);
    ok(r, words.length >= 5, "没打词时给常用词按钮（共 " + words.length + " 个）");

    /* 打「梯」：两条，按时间（新的在前） */
    const inp = doc.getElementById("skw");
    inp.value = "梯";
    inp.dispatchEvent(new win.Event("input"));
    await wait(60);
    let rows = [...doc.querySelectorAll("#sbody .srow")];
    ok(r, rows.length === 2, "搜「梯」找到 2 条（实 " + rows.length + "）");
    ok(r, rows.length === 2 && /家里梯子断了/.test(rows[0].textContent),
       "默认按时间：刚发的排在前");
    const marks = [...doc.querySelectorAll("#sbody .srow .stit2 mark")].map((m) => m.textContent);
    ok(r, marks.length >= 2 && marks.every((m) => m === "梯"),
       "命中的字标了色（共 " + marks.length + " 处，都是「梯」）");
    const foot = rows[0] ? rows[0].querySelector(".sfoot").textContent : "";
    ok(r, /人看过/.test(foot), "条目底下写了多少人看过（实「" + foot + "」）");
    ok(r, /#二手闲置#/.test(foot), "带圈子的条目标出圈子（实「" + foot + "」）");
    ok(r, rows[0] && /刘凤/.test(rows[0].querySelector(".snick").textContent),
       "条目里有发帖人名字");
    ok(r, rows[0] && /前$|刚刚/.test(rows[0].querySelector(".stime").textContent),
       "条目里有时间（实「" + (rows[0] ? rows[0].querySelector(".stime").textContent : "") + "」）");
    ok(r, rows[0] && /post\.html\?id=21/.test(rows[0].getAttribute("href") || ""),
       "点条目能进这条帖子");

    /* 换页签：按浏览排，看的人多的（30 次）到前面 */
    doc.querySelector('#stabs button[data-sort="view"]').click();
    await wait(60);
    rows = [...doc.querySelectorAll("#sbody .srow")];
    ok(r, rows.length === 2 && /张国强/.test(rows[0].textContent),
       "切「最多人看」：被看 30 次的那条排到前面");
    ok(r, doc.querySelector('#stabs button[data-sort="view"]').getAttribute("aria-pressed") === "true"
       && doc.querySelector('#stabs button[data-sort="time"]').getAttribute("aria-pressed") === "false",
       "页签的选中态跟着走");

    /* 搜人名：老人会说「搜搜刘凤说的」 */
    inp.value = "刘凤";
    inp.dispatchEvent(new win.Event("input"));
    await wait(60);
    rows = [...doc.querySelectorAll("#sbody .srow")];
    ok(r, rows.length === 1, "按发帖人名字也能搜到（实 " + rows.length + " 条）");

    /* 没结果：说清是「社区里没人说过」，不是「连不上」——
       这两种情况说反了，老人会以为网络坏了，一直重试。 */
    inp.value = "李子树";
    inp.dispatchEvent(new win.Event("input"));
    await wait(60);
    const empty = doc.querySelector("#sbody .sempty");
    ok(r, !!empty && /还没人说过/.test(empty.textContent),
       "没结果时说「还没人说过」（实「" + (empty ? empty.textContent.trim() : "无") + "」）");
    ok(r, !!empty && !/连不上/.test(empty.textContent),
       "没结果不说成「连不上」（反证）");

    /* 返回：整页关掉，首页还是走之前那三段，不残留一堆结果 */
    doc.getElementById("searchBack").click();
    await wait(60);
    ok(r, !doc.getElementById("searchPage").classList.contains("on"), "点返回回到社区");
    ok(r, doc.querySelectorAll("#list .srow").length === 0,
       "首页列表里不残留搜索结果（反证）");
    ok(r, doc.getElementById("skw").value === "", "回来时搜索词清空了（下次进来是干净的）");

    /* 手机系统返回键（2026-12-13）：页面按钮拦不到它。
       不压历史记录的话，老人一按返回就被弹回上一页，社区也没了。
       这条钉住「popstate 能把搜索页关掉、且停在社区」。 */
    doc.getElementById("searchBtn").click();
    await wait(60);
    ok(r, doc.getElementById("searchPage").classList.contains("on"), "再开一次搜索页");
    win.dispatchEvent(new win.PopStateEvent("popstate", { state: {} }));
    await wait(60);
    ok(r, !doc.getElementById("searchPage").classList.contains("on"),
       "按手机返回键是关掉搜索页，不是退出社区");
    ok(r, !!doc.querySelector('.topbar h1'), "返回之后还停在社区页");
  }, (url) => (isFeed(url)
    ? Promise.resolve({ ok: true, status: 200, json: async () => FEED_S })
    : Promise.reject(new Error("no network"))));

  /* 反证（源码层）：旧的小窗搜索必须连样式一起删干净 ——
     只删 HTML、留着 .srchline / .sinput 这些类，下次有人照着类名改，
     改的是一段永远走不到的样式（2026-12-13 这类问题已踩过两次）。 */
  /* 「还在取」和「取不到」必须分开说（2026-12-13）。
     两种都写「连不上」，网明明是好的，他会一直去拔路由器；
     反过来，真断网了却说「稍等」，他就会一直等下去。 */
  await run("community.html", async (doc, win, r) => {
    doc.getElementById("searchBtn").click();
    await wait(60);
    const inp = doc.getElementById("skw");
    inp.value = "梯";
    inp.dispatchEvent(new win.Event("input"));
    await wait(40);
    const em = doc.querySelector("#sbody .sempty");
    ok(r, !!em && /正在取/.test(em.textContent),
       "数据还在路上时说「正在取」（实「" + (em ? em.textContent.trim() : "无") + "」）");
    ok(r, !!em && !/连不上/.test(em.textContent), "不把「还在取」说成断网（反证）");
  }, () => new Promise(() => {}));      // 永远不返回：模拟网络慢

  await run("community.html", async (doc, win, r) => {
    await wait(120);
    doc.getElementById("searchBtn").click();
    await wait(60);
    const inp = doc.getElementById("skw");
    inp.value = "梯";
    inp.dispatchEvent(new win.Event("input"));
    await wait(40);
    const em = doc.querySelector("#sbody .sempty");
    ok(r, !!em && /连不上/.test(em.textContent),
       "真取不到时才说「连不上」（实「" + (em ? em.textContent.trim() : "无") + "」）");
  }, () => Promise.reject(new Error("no network")));

  await run("community.html", async (doc, win, r) => {
    const src = fs.readFileSync(path.join(ROOT, "community.html"), "utf8");
    ok(r, src.indexOf("sheetSearch") < 0, "旧搜索小窗（sheetSearch）已删（反证）");
    ok(r, src.indexOf("hotwords") < 0, "旧常用词块（hotwords）已删（反证）");
    ok(r, src.indexOf("srchline") < 0, "旧结果横幅（srchline）已删（反证）");
    ok(r, src.indexOf("searchGo") < 0, "旧「找一找」按钮已删（反证）");
  });

  const feedOnlySpy = (url) => {
    if (isFeed(url)) return Promise.resolve({ ok: true, status: 200, json: async () => ONE_POST });
    return Promise.reject(new Error("no network"));
  };

  let likeBody = null;
  const likeSpy = (url, opt) => {
    const u = String(url);
    if (u.indexOf("/up") >= 0) {
      try { likeBody = JSON.parse((opt && opt.body) || "{}"); } catch (e) { likeBody = {}; }
      return Promise.resolve({ ok: true, status: 200, json: async () => ({ up_count: 42, already: false }) });
    }
    /* 赞数写 41，点完服务端回 42 —— 好验「显示的是服务端的数，不是本地加一」。 */
    if (isFeed(u)) return Promise.resolve({ ok: true, status: 200, json: async () => ONE_POST });
    return Promise.reject(new Error("no mock for " + u));
  };
  await run("community.html", async (doc, win, r) => {
    await wait(600);
    /* 挑一条**赞数不是 0** 的：0 的帖子点前点后都是 0，
       拿它当样本，断言等于什么都没测（同值比较恒成立）。 */
    const pup = doc.querySelector('.pfoot .pup[data-pid="1"]') || doc.querySelector(".pfoot .pup");
    ok(r, !!pup, "帖子底部有点赞键");
    if (!pup) return;
    const pid = pup.getAttribute("data-pid");
    const numOf = () => parseInt((pup.textContent || "").replace(/\D/g, ""), 10) || 0;

    const ev = new win.MouseEvent("click", { bubbles: true, cancelable: true });
    pup.dispatchEvent(ev);
    ok(r, ev.defaultPrevented, "点赞不顺着链点进帖子详情（拦了默认行为）");
    await wait(200);
    ok(r, pup.classList.contains("on"), "点完变「已赞」的样子");
    ok(r, numOf() === 42, "显示的是服务端回的 42，不是本地加一（" + numOf() + "）");
    ok(r, win.localStorage.getItem("ylzs_like_" + pid) === "1", "赞过记在本机（下次进来还是红的）");

    /* 同一条不许赞第二次：后台按人去重，前端也不该再发一次请求 */
    const before = numOf();
    pup.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
    await wait(100);
    ok(r, numOf() === before, "再点不重复计数（" + numOf() + "）");
    ok(r, pup.classList.contains("on"), "已赞的保持红着");
    /* 一人一票靠的是 viewer 各不相同 */
    ok(r, !!likeBody && typeof likeBody.viewer === "string" && likeBody.viewer.length >= 6,
       "请求带了本机生成的 viewer（" + ((likeBody && likeBody.viewer) || "无") + "）");
    ok(r, !likeBody || likeBody.viewer !== "我",
       "viewer 不是写死的「我」（写死就全站共用一个赞）");
    ok(r, win.localStorage.getItem("ylzs_uid") === (likeBody && likeBody.viewer),
       "这串 id 存在本机，下次还是同一个人");
  }, likeSpy);

  /* 连不上时：那一下必须退回去，不许留在屏幕上骗他「赞好了」。
     老人不会去核对，他会以为街坊已经看见了。
     这里点前、点后各读一次数字 —— 两次数分别读，才不是同值比较。 */
  await run("community.html", async (doc, win, r) => {
    await wait(600);
    const pup = doc.querySelector('.pfoot .pup[data-pid="1"]') || doc.querySelector(".pfoot .pup");
    if (!pup) { ok(r, false, "没找到点赞键"); return; }
    const rd = () => parseInt((pup.textContent || "").replace(/\D/g, ""), 10);
    const before = rd();
    ok(r, before > 0, "样本帖的赞数是正的（" + before + "）");
    pup.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
    await wait(200);
    ok(r, !pup.classList.contains("on"), "没网时不装作已赞");
    ok(r, rd() === before, "没网时数字退回原样（" + rd() + "）");
    ok(r, win.localStorage.getItem("ylzs_like_" + pup.getAttribute("data-pid")) === "0",
       "没网不记成已赞");
  }, feedOnlySpy);

  /* ── 社区24小时热榜：一行一条的排行榜（2026-12-13）──────────
     用户原话：「热榜前十按浏览量的进行排榜，名称改成社区24小时热榜；
     考虑到有些人爱发长贴，此榜单参考 [榜单模板] 排序，点击对应的标题行再进行帖子的展开」。
     四件事要钉死：
       ① tab 上的名字真的换了（不是只改了后端注释）；
       ② 这一段走 .hotrow 排行榜，不再是 .pcard 卡片（卡片一屏一条半，十张翻不动）；
       ③ 长标题在榜上只占一行，第二句不许漏进 DOM；
       ④ 点整行去详情页（post.html?id=…）—— 那才是「展开」。
     标题故意放一条 70 字的：只在源码里查 CSS 不够，
     得让这条真的出现在 DOM 里，才能证明截断那一步真的执行了。 */
  const FEED_HOT = {
    notice: "",
    latest: [],
    pending: [],
    hot: [
      { id: 31, nickname: "李桂兰", kind: "chat",
        text: "谁家的猫走丢了。在 3 号楼车棚蹲了两天了，黄花的，见人不躲。",
        view_count: 412, up_count: 8, reply_count: 4, hours: 3,
        review_status: "ok", pic_count: 0, thumb: "" },
      { id: 32, nickname: "社区医院", kind: "notice",
        text: "周四上午义诊。量血压血糖，带医保卡。",
        view_count: 233, up_count: 6, reply_count: 0, hours: 5,
        review_status: "ok", pic_count: 0, thumb: "" },
      { id: 33, nickname: "王秀英", kind: "chat",
        text: "我这条特别长要说清楚一件事情的来龙去脉从早上起来到晚上睡觉中间发生了什么事情"
            + "我都要一句一句讲完这样大家才听得明白所以我写得比较长后排的别嫌我啰嗦啊。",
        view_count: 12000, up_count: 2, reply_count: 1, hours: 9,
        review_status: "ok", pic_count: 0, thumb: "" },
    ],
  };
  await run("community.html", async (doc, win, r) => {
    await wait(600);
    const tab = doc.querySelector('#feedtabs button[data-seg="hot"]');
    ok(r, !!tab && tab.textContent.trim() === "社区24小时热榜",
       "tab 上写的是「社区24小时热榜」（实：" + (tab && tab.textContent.trim()) + "）");
    if (!tab) return;
    tab.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
    await wait(200);

    const rows = [...doc.querySelectorAll("#list .hotrow")];
    ok(r, rows.length === 3, "榜上是 3 行（mock 给 3 条），实 " + rows.length + " 行");
    ok(r, doc.querySelectorAll("#list .pcard").length === 0,
       "这一段不再画卡片（卡片一屏一条半，十条翻不动）");
    if (!rows.length) return;

    ok(r, rows[0].querySelector(".hotno").textContent === "1" && rows[0].classList.contains("top3"),
       "第 1 行序号是 1，并且按前三名高亮");
    /* 第 3 名也得在前三里 —— 只验第 1 名，把条件写成 i < 3 或 i < 1 都看不出来 */
    ok(r, rows.length === 3 && rows[2].classList.contains("top3"), "第 3 行也在前三名里");

    ok(r, rows[0].querySelector(".hotv").textContent === "412",
       "右边写浏览量（实：" + rows[0].querySelector(".hotv").textContent + "）");
    ok(r, rows[2].querySelector(".hotv").textContent === "1.2万",
       "上万写成「1.2万」，不写 7.1K（老人不认那个字母）");

    ok(r, /^post\.html\?id=31/.test(rows[0].getAttribute("href") || ""),
       "点这一行去详情页展开全文（href=" + rows[0].getAttribute("href") + "）");

    const lt = rows[2].querySelector(".hott").textContent || "";
    ok(r, lt.length > 0 && lt.length <= 20,
       "长贴的标题只留一行（" + lt.length + " 字）");
    /* 第二句在 DOM 里查不到 —— 前 20 字里就带着「来龙去脉」，
       所以不能拿第一句里的词当前提，只能拿第二句独有的词。 */
    ok(r, !/后排的别嫌我/.test(lt),
       "长贴第二句没被塞进榜单那一行：" + lt.slice(0, 26));
    /* 短标题原样留着，不许被截成「谁家的猫走丢…」 */
    ok(r, rows[0].querySelector(".hott").textContent === "谁家的猫走丢了",
       "短标题原样显示（实：" + rows[0].querySelector(".hott").textContent + "）");

    const foot = doc.querySelector("#list .hotfoot");
    ok(r, !!foot && /看过/.test(foot.textContent), "榜底有一句说明右边是啥：" + (foot && foot.textContent));
  }, (url) => (isFeed(url)
    ? Promise.resolve({ ok: true, status: 200, json: async () => FEED_HOT })
    : Promise.reject(new Error("no network"))));

  /* ── 设置页：说话快慢（2026-12-04 晚新做的一档）──────────────
     为什么要守：老人嫌它说得快，我们原来只能答「字能调」—— 答的是另一件事。
     现在真做了三档，就得钉住：那一行在、三档字对、点了存得住。
     存的必须是 slow/mid/fast 三个词，不许存 -200 ——
     那个数是给华为云的，塞进浏览器自带合成的 rate 会变成负数（等于不念）。 */
  await run("settings.html", async (doc, win, r) => {
    await wait(300);
    const seg = doc.querySelector('.seg[data-key="speed"]');
    ok(r, !!seg, "设置页有「快慢」三档");
    if (!seg) return;
    const vs = [...seg.querySelectorAll("button")].map((b) => b.getAttribute("data-v"));
    ok(r, vs.join(",") === "slow,mid,fast", "三档值 = " + vs.join(","));
    const words = [...seg.querySelectorAll("button")].map((b) => b.textContent.trim());
    ok(r, words.length === 3 && /慢/.test(words[0]) && /快/.test(words[2]),
       "三档写的是人话：" + words.join("/"));

    const slow = seg.querySelector('button[data-v="slow"]');
    slow.dispatchEvent(new win.MouseEvent("click", { bubbles: true, cancelable: true }));
    ok(r, win.localStorage.getItem("ylzs_speed") === "slow", "点「慢一点」存成 slow");
    ok(r, slow.getAttribute("aria-pressed") === "true", "点完当场是选中态");
    /* 存进去的数只能是这三个词：写数字迟早有人把服务端那套 -500~500 搬进来 */
    ok(r, /^(slow|mid|fast)$/.test(win.localStorage.getItem("ylzs_speed") || ""),
       "存的是词不是数字（两套单位不混用）");
  });

  /* ── 「它记得我什么」已从设置页删掉（2026-12-13）────────────
     用户原话：「『它记得我说什么』这一行没用，都没做功能，直接删」。
     他看到的就是一块永远空着的面板。
     事实核对过：接口和写入**都真在**（线上 GET /api/v2/me/memory 返 ok:true、n:0，
     healthlog.absorb 会往 ctx.hl.items 里追加），空是因为演示会话里还没人说过那种话。
     但按他说的删了。这块断言从此反向：页面不许再有它，也不许再偷偷发那个请求。 */
  await run("settings.html", async (doc, win, r) => {
    await wait(200);
    ok(r, !doc.getElementById("mems"), "设置页没有「它记得我什么」这一栏了");
    const h2s = [...doc.querySelectorAll(".blk > h2")].map((h) => h.textContent.trim());
    ok(r, !h2s.some((t) => /它记得我|记得我说/.test(t)), "标题里也不许再出现这一行：" + h2s.join("/"));
    const SRC = fs.readFileSync(path.join(ROOT, "settings.html"), "utf8");
    /* 查的是「真发请求」这一行，不是注释 —— 注释里还写着那个路径名，
       拿裸路径当判据会永远红（跟 12-12 那次把注释当页面文字是同一类错）。 */
    ok(r, !/YL\.req\("\/api\/v2\/me\/memory/.test(SRC), "页面不再发记忆查询（不留没人看的请求）");
    /* 后端两个接口是**故意留着**的：不生成数据、不占屏幕，留着是为了有一天要恢复时
       只补 8 行 HTML。这里钉住它还在，免得谁看见前端没用了就顺手删了接口。 */
    const API = fs.readFileSync(path.join(ROOT, "..", "v2api", "main.py"), "utf8");
    ok(r, /@app\.get\("\/api\/v2\/me\/memory"\)/.test(API), "后端查记忆的接口还在（留作以后恢复）");
  });

  /* ── 全站：var(--x) 里的变量必须真的定义过（2026-12-05）────────
     起因：给「说完了」那颗键写样式时用了 `var(--soft)` 和 `var(--fs-md)`，
     这两个变量**根本不存在**。浏览器遇到不存在的自定义属性不会报错，
     只是这一条声明作废 —— 颜色和字号悄悄变成继承值，页面上看着「也行」，
     于是谁也不会去查。同一天里连踩两个，说明这不是手滑，是同族：
     **凡是靠名字引用的东西（变量、键、函数），写错名字都是静默失效。**
     所以把它变成一条全站断言：只要 var() 里出现没定义的名字就红。 */
  {
    const r = { file: "全部页面（CSS 变量，源码）", pass: [], fail: [], errors: [] };
    const defined = new Set();
    const used = new Map();
    /* 先剥掉 /* … *\/ 注释再扫 —— 注释里写「别用 var(--soft)」时不该报错。
       第一版没剥，结果它把注释里的示例当成真用法报了红（假绿的反面：假红）。 */
    const noComment = (s) => s.replace(/\/\*[\s\S]*?\*\//g, "");
    const addDef = (s) => {
      for (const m of noComment(s).matchAll(/(--[a-zA-Z0-9_-]+)\s*:/g)) defined.add(m[1]);
    };
    const addUse = (s, f) => {
      /* 只认 var(--x) 这种「没有退路」的写法。var(--x, #abc) 自带备用值，
         变量不存在也能出颜色，不算错（help.html 就是这么写的）。 */
      for (const m of noComment(s).matchAll(/var\(\s*(--[a-zA-Z0-9_-]+)\s*\)/g)) {
        if (!used.has(m[1])) used.set(m[1], new Set());
        used.get(m[1]).add(f);
      }
    };
    const css = fs.readFileSync(path.join(ROOT, "assets/app.css"), "utf8");
    addDef(css);
    addUse(css, "assets/app.css");
    for (const f of fs.readdirSync(ROOT).filter((x) => x.endsWith(".html"))) {
      const s = fs.readFileSync(path.join(ROOT, f), "utf8");
      addDef(s);
      addUse(s, f);
    }
    const missing = [...used.keys()].filter((v) => !defined.has(v));
    ok(r, missing.length === 0,
       missing.length
         ? "有 var() 用了没定义的变量：" + missing.slice(0, 8).join(" ") +
           "（在 " + [...used.get(missing[0])].join(",") + "）"
         : "所有 var(--x) 都有定义（共 " + used.size + " 个名字）");
    results.push(r);
  }

  /* ── 2026-12-07：开场文案 / 对话区滚动 / 底部提示 / 小包自我介绍 ──────
     这一批都是「改一句话」，但每句都在老人第一眼看得见的位置，
     而改错的方式全是静默的：指了一个不存在的键（空格），
     或者说了它办不到的事（小包许诺缴费）。所以逐句钉住，并且钉方向 ——
     不光要"有新的"，还要"没有旧的"：旧串留在注释或另一条分支里，照样能绿。
     注意反证必须剥注释：这轮改的注释里正写着「原来写『点一条，我细讲』」，
     不剥就会把说明文字当成残留代码，报一条假红。 */
  {
    const r = { file: "开场引导与对话区滚动（源码）", pass: [], fail: [], errors: [] };
    const appjs = fs.readFileSync(path.join(ROOT, "assets/app.js"), "utf8");
    const appcss = fs.readFileSync(path.join(ROOT, "assets/app.css"), "utf8");
    const chat = fs.readFileSync(path.join(ROOT, "chat.html"), "utf8");
    const elf = fs.readFileSync(path.join(ROOT, "elf.html"), "utf8");
    const strip = (s) => String(s)
      .replace(/<!--[\s\S]*?-->/g, "")
      .replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/(^|\n)\s*\/\/[^\n]*/g, "\n");
    const A = strip(appjs), C = strip(chat), EL = strip(elf);

    ok(r, /欢迎使用「银龄智声」/.test(A), "欢迎语点名「银龄智声」");
    ok(r, /点下面「功能区域」里的选项/.test(A), "欢迎语把下一步指到功能区域");
    ok(r, !/我是小智，这是「银龄智声」/.test(A), "旧欢迎语已撤（反证）");

    ok(r, /"fhead",\s*"功能区域"/.test(A), "功能卡标题是「功能区域」");
    ok(r, !/点一条/.test(A), "「点一条」已从代码里撤干净（反证）");

    ok(r, /id="imehint"/.test(C), "底部提示有 id，脚本能改它");
    ok(r, /点右边的话筒说/.test(C), "默认提示指向话筒");
    ok(r, !/长按空格/.test(C), "「长按空格」已撤（那键要键盘弹出后才有）");
    ok(r, /用键盘上的小话筒说/.test(A) && /getUserMedia/.test(A),
       "http 下改指输入法小话筒，不指按了没反应的键");

    /* 不剥注释就测不出来：mheight 那段的说明文字里也写着「min-height: 0」，
       删掉真声明后正则照样命中注释，报一条假绿（反证时抓到的：5 组里就这条没红）。
       断言必须对着剥完注释的源码跑。 */
    const CSS = strip(appcss);
    ok(r, /\.msgs\s*\{[^}]*min-height:\s*0/.test(CSS),
       "对话区有 min-height: 0（缺了内容一超就滑不动）");
    ok(r, /-webkit-overflow-scrolling:\s*touch/.test(CSS), "对话区开了惯性滚动");

    ok(r, /function firstHello/.test(EL), "小包有首次问候");
    ok(r, /专属陪伴精灵/.test(EL), "小包自我介绍说清身份");
    const iHello = EL.indexOf("|| firstHello(text)");
    const iName = EL.indexOf("text.indexOf(name()) >= 0");
    ok(r, iHello > 0 && iName > 0 && iHello < iName,
       "firstHello 排在「叫名字就应」之前（否则「你好，小包」永远介绍不了自己）");
    ok(r, !/可以问我关于网上生活缴费/.test(EL), "没把小智的办事能力揽到小包身上（反证）");
    ok(r, /回小智那页/.test(EL), "办事指回小智，不是揽下来");
    results.push(r);
  }

  /* ══ 2026-12-11 荣耀机实测报上来的三件 ═══════════════════════
     ① 小智说话时，输入框右边那颗话筒变成「正在说…」并高亮，老人以为不能开口；
        而且长话念到一半自己停。
     ② 「我要办事」还是老套路（上面那组已经改成小窗）。
     ③ 小包听不懂「我肚子疼」，而且老人看不着自己说的话。
     这一组钉死这三件，附带一条 browse.html 与 app.js 只有一份步骤的反证。 */
  await run("chat.html", async (doc, win, r) => {
    /* 假合成器：jsdom 没有 speechSynthesis，真机也没有可靠的回调。
       这里只要"念了什么、分几段"，所以让它收到就念完（同步触发 onend）。 */
    const said = [];
    win.SpeechSynthesisUtterance = function (t) { this.text = t; };
    win.speechSynthesis = {
      paused: false,
      speaking: false,
      speak(u) {
        said.push(String(u.text || ""));
        if (u.onstart) u.onstart();
        setTimeout(function () { if (u.onend) u.onend(); }, 0);
      },
      cancel() {},
      resume() {},
      getVoices() { return []; }
    };

    /* ①-1 长话必须切段：一条 utterance 念到底，安卓系统 TTS 会在中途断，
       断在哪儿各家不一样，老人听到的就是"说到一半没了"。 */
    const LONG = "交电费我陪您走，一共四步，您自己点。钱从您自己的账户出，我不碰您的钱。"
      + "户号在旧的交费单子上，十位数字；输进去点查询，先看户名是不是自己家，不是就别付。";
    win.YL.speak(LONG, {});
    await wait(600);
    ok(r, said.length >= 3, "长话被切成多段念（不是一条念到底，否则会被系统掐断）");
    ok(r, said.every((s) => s.length <= 26), "每一段都不超过 26 字（离各家引擎的断点还远）");
    ok(r, said.join("").replace(/[，。；]/g, "").indexOf("户号在旧的交费单子上") >= 0,
      "切段没把话切丢（关键句还在）");
    ok(r, said.join("").length >= LONG.replace(/\s/g, "").length - 6, "分段后总长度没缩水");

    /* ①-2 播报中那颗话筒不许变脸 —— 它是老人唯一能开口的地方。
       通话页（voiceOnly）例外：那一页除了它没有别的键。 */
    const api = doc.querySelector(".composer").__api;
    api.setSpeaking(true);
    await wait(20);
    const vbtn = doc.querySelector(".composer .vbtn");
    ok(r, vbtn.textContent.indexOf("正在说") < 0, "对话页播报中话筒键不变「正在说…」");
    ok(r, !vbtn.classList.contains("speaking"), "对话页播报中话筒键不高亮");
    api.setSpeaking(false);

    /* ①-3 源码反证：那颗键的「正在说」只在 voiceOnly 下才允许出现。 */
    ok(r, /if \(speaking && opt\.voiceOnly\)/.test(APP),
      "「正在说…」只在通话页（voiceOnly）出现（源码）");
    ok(r, !/if \(working \|\| rec \|\| speaking\) return;/.test(APP),
      "播报中按话筒不再直接 return（原来按下去毫无反应）");
  });

  await run("elf.html", async (doc, win, r) => {
    const FALL = ["嗯，我在听。您接着说。", "您说，我不催。", "我在这儿呢。您慢慢讲。"];
    async function say(text) {
      const input = doc.querySelector(".composer input");
      input.value = text;
      input.dispatchEvent(new win.Event("input", { bubbles: true }));
      doc.querySelector(".composer .vbtn")
        .dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
      await wait(60);
      return {
        reply: (doc.getElementById("say") || {}).textContent || "",
        you: (doc.getElementById("you") || {}).textContent || ""
      };
    }

    /* ③-1 疼：肚子/头/牙/胃/嗓子原来一个都不认，全落兜底 */
    const a = await say("我肚子疼");
    ok(r, a.reply && FALL.indexOf(a.reply) < 0, "「我肚子疼」不再回「我在听」那套兜底");
    ok(r, a.reply.indexOf("疼") >= 0, "回的话接的是「疼」这件具体事");
    const b = await say("我头疼");
    ok(r, b.reply && FALL.indexOf(b.reply) < 0, "「我头疼」也接得住");
    const c = await say("我牙疼");
    ok(r, c.reply && FALL.indexOf(c.reply) < 0, "「我牙疼」也接得住");

    /* ③-2 孩子生病仍然推给小智 —— 不能让新的疼词把孩子那条抢走 */
    const d = await say("我孙子肚子疼");
    ok(r, d.reply.indexOf("小智") >= 0, "孩子肚子疼还是推给小智（新加的词不许抢这条）");
    /* ③-3 老人自己摔了，不许再说"孩子的事" */
    const e = await say("我摔了一跤");
    ok(r, e.reply.indexOf("孩子的事") < 0, "老人自己摔了，不说「孩子的事」（旧错）");

    /* ③-4 看得到自己说的话 */
    ok(r, a.you.indexOf("您说：") === 0 && a.you.indexOf("我肚子疼") >= 0,
      "屋里显示老人自己说的那句（「您说：我肚子疼」）");
    ok(r, doc.getElementById("talk").hidden === false, "有话说时气泡是显示的");
    /* 反证：说一句认不出的话，也要先把他的话摆出来 */
    await wait(20);
    const g = await say("门口那棵树今年没发芽");
    ok(r, g.you.indexOf("门口那棵树") >= 0, "认不出的话也照样显示原话（不许只在认得出时才显示）");
  });

  /* ══ 小包屋也得上网（2026-12-11 用户原话：「小智小包必须有联网获取信息的能力」）
     钉三件事：
       ① 问外头的事，它真去查，而且说明是它在说（口吻要分得开）
       ② 查到就念给老人（不是又丢回本地那句「这事儿得看通知」）
       ③ 后端说不管 / 网不通 → 必须换回落地的句子。
          停在「我替您瞅一眼啊…」上比不查更糟：老人会一直等一个永远不来的答案。 */
  await run("elf.html", async (doc, win, r) => {
    const calls = [];
    let mode = "ok";
    win.YL.req = function (url) {
      calls.push(String(url));
      if (mode === "fail") return Promise.reject(new Error("no net"));
      if (mode === "not_mine") {
        return Promise.resolve({ ok: false, why: "not_mine", say: "" });
      }
      return Promise.resolve({
        ok: true, why: "", kind: "topic",
        say: "我替您瞅了一眼 —— 这几天新闻里提到养老金了："
           + "· 中央明确明年继续提高城乡居民和退休人员养老金",
        items: ["中央明确明年继续提高城乡居民和退休人员养老金"],
        src: { org: "今日要闻", url: "https://60s.viki.moe/v2/60s" },
      });
    };
    async function say2(text, ms) {
      const input = doc.querySelector(".composer input");
      input.value = text;
      input.dispatchEvent(new win.Event("input", { bubbles: true }));
      doc.querySelector(".composer .vbtn")
        .dispatchEvent(new win.MouseEvent("click", { bubbles: true }));
      await wait(ms || 240);
      return (doc.getElementById("say") || {}).textContent || "";
    }

    const a = await say2("养老金今年涨了吗");
    ok(r, calls.some((u) => u.indexOf("/api/v2/lookup") >= 0), "问外头的事会去后端查");
    ok(r, calls.length > 0 && calls[0].indexOf("who=elf") >= 0,
      "查的时候说明是它在说（口吻才分得开）");
    ok(r, a.indexOf("养老金") >= 0, "查到的念给老人听（不是丢回本地那句）");
    ok(r, a.indexOf("我替您瞅一眼啊") < 0, "占位句被真结果换掉了（不许停在半路）");

    /* 含「补贴」但只是一句陈述 —— 前端会问，后端必须说不归它管。
       这一条同时盯着「两套判据」：前端若自己下结论，就会绕过后端答错事。 */
    mode = "not_mine";
    const b = await say2("我闺女单位发补贴了", 240);
    ok(r, b.indexOf("我替您瞅一眼啊") < 0, "后端说不管时也要换回落地的句子");

    mode = "fail";
    const c = await say2("医保有没有新政策", 280);
    ok(r, c && c.indexOf("我替您瞅一眼啊") < 0, "网不通时照样说话（不许冻结在那句占位上）");

    /* 源码级：判断权在后端，前端只决定「要不要多问一句」。 */
    const ES = fs.readFileSync(path.join(ROOT, "elf.html"), "utf8");
    ok(r, /lookup\?who=elf/.test(ES), "调的是后端那个接口（源码）");
    ok(r, /not_mine/.test(ES), "前端认得「后端说不管」这个回执（源码）");
    ok(r, /LOOK_WORDS/.test(ES), "前端那组词只用来决定要不要问（不是第二套判据）");
  });

  /* 反证：步骤只有一份。browse.html 里若再自己写一份 STEPS，
     小窗和它早晚会对不上 —— 这条专门盯住那次"搬走"。 */
  (function () {
    const r = { file: "步骤数据只有一份（源码）", errors: [], pass: [], fail: [] };
    const browse = fs.readFileSync(path.join(ROOT, "browse.html"), "utf8");
    ok(r, /var STEPS = SVC\.STEPS/.test(browse), "browse.html 读的是 window.YL.SVC 那一份");
    ok(r, !/网上国网"，认准 95598/.test(browse), "browse.html 里没有第二份步骤正文（反证）");
    ok(r, /window\.YL\.SVC\s*=/.test(APP), "步骤数据定义在 app.js 的 window.YL.SVC");
    const S = APP.slice(APP.indexOf("window.YL.SVC"));
    ["pay", "reg", "car"].forEach(function (k) {
      ok(r, new RegExp("\\b" + k + ":\\s*\\[").test(S), "SVC 里有 " + k + " 的四步");
    });
    results.push(r);
  })();

  /* ══ 小包那条「今天的事」：打过卡就别再劝、右边给一颗叉（2026-12-14）══
     用户原话：「这个打过卡还是会出现提示栏，请修复，并加上『叉叉』按键，
     以便用户反感过多信息杂糅，可以直接关闭当前提示栏」。
     两件事都要钉：① 打卡后这条自己收起来（他的原话是「还出现」）；
     ② 右边那颗叉真的能关，而且只关今天一天。 */
  const _ypad = (n) => (n < 10 ? "0" + n : String(n));
  const _yd = new Date();
  const TODAY_KEY = _yd.getFullYear() + "-" + _ypad(_yd.getMonth() + 1) + "-" + _ypad(_yd.getDate());
  function elfState(checked) {
    return {
      ylzs_elf_v1: JSON.stringify({
        adoptedAt: Date.now() - 86400000 * 30,
        nickname: "小包",
        points: checked ? 5 : 0,
        checks: checked ? (function () { const o = {}; o[TODAY_KEY] = 5; return o; })() : {},
        reminds: [],
        notifyOn: false,
      }),
    };
  }

  await run("elf.html", async (doc, win, r) => {
    const bar = doc.querySelector(".todaybar");
    const line = doc.querySelector(".todayline");
    const x = doc.querySelector(".todayx");
    ok(r, !!bar && bar.hidden === false, "还没打卡：这条「今天的事」是显示的");
    ok(r, !!line && /打个卡就成/.test(line.textContent),
       "还没打卡时写的是「今天没事 · 打个卡就成」（实：" + (line && line.textContent) + "）");
    ok(r, !!x, "右边有一颗叉");
    ok(r, x && x.getAttribute("aria-label") === "关掉这条提示",
       "叉有念得出来的名字（读屏不会只念一个「叉」）");
    ok(r, x && x.tagName === "BUTTON" && !line.contains(x),
       "叉是独立的一颗按钮，没塞进「看全部」那颗里（按钮里套按钮会被浏览器拆开）");
    x.click();
    await wait(30);
    ok(r, bar.hidden === true, "按叉之后这条当场收起来");
    ok(r, win.localStorage.getItem("ylzs_today_off") === TODAY_KEY,
       "记的是今天这一天（明天还回来，不是永久关掉）");
  }, null, elfState(false));

  await run("elf.html", async (doc, win, r) => {
    const bar = doc.querySelector(".todaybar");
    ok(r, !!bar && bar.hidden === true,
       "今天已经打过卡、又没有要办的事：这条整条收起来（不再劝他打一次）");
    /* 只看 hidden 属性不够：.todaybar 自己写了 display:flex，
       没有配对规则的话元素照样显示，属性是真、眼睛看不见（这个坑踩过）。
       jsdom 的 getComputedStyle 会把 UA 自带的 [hidden] 规则算进来，
       在这上面反证不会红 —— 所以直接查样式表里那条配对规则在不在。 */
    const css = fs.readFileSync(path.join(ROOT, "assets", "app.css"), "utf8");
    ok(r, /\.todaybar\[hidden\]\s*\{[^}]*display:\s*none/.test(css),
       "样式表里有 .todaybar[hidden]{display:none} 这条配对（不然 display:flex 会压过 hidden）");
    ok(r, /\.todaybar\s*\{[^}]*display:\s*flex/.test(css), ".todaybar 本身是 flex 一行");
    ok(r, !!doc.querySelector(".todayx"), "收起来的时候叉还在（只藏条，不拆按钮）");
  }, null, elfState(true));

  /* ══ 社区范围：默认全国 + 按定位改地名 + 先申请位置权限（2026-12-14）══
     用户三条：默认全国；「本小区」改成按位置叫名字；先申请地址权限、
     并显示当前定位。地名是内置点位表就近认的，所以要能单独验。 */
  await run("community.html", async (doc, win, r) => {
    ok(r, doc.getElementById("regionName").textContent === "全国", "默认范围就是「全国」");
    ok(r, /level=nation/.test(String(win.__lastFetchUrl || "")),
       "首屏真的按全国去取数（实：" + win.__lastFetchUrl + "）—— 写着全国、取的却是本小区，是最难看出来的一种错");
    const nb = doc.querySelector('#regions button[data-level="nation"]');
    ok(r, nb && nb.getAttribute("aria-pressed") === "true", "弹层里「全国」是选中的那一个");
    const cb = doc.querySelector('#regions button[data-level="community"]');
    ok(r, cb && cb.textContent === "本区域", "没定位时第二档叫「本区域」（实：" + (cb && cb.textContent) + "）");
    /* 只看看得见的地方（顶栏 + 弹层）。body.innerHTML 会把 <style> 里的
       注释也算进去 —— 那样这条会因为一句注释而红，红得毫无意义。 */
    const visible = doc.querySelector(".topbar").textContent +
                    doc.getElementById("sheetRegion").textContent;
    ok(r, visible.indexOf("本小区") < 0, "看得见的地方不再出现「本小区」（反证）");
    const line = doc.getElementById("locLine");
    ok(r, !!line && /还没定位/.test(line.textContent), "没定位就直说没定位，不假装知道他在哪");
    ok(r, /本区域/.test(line.textContent), "还告诉他点哪一颗才申请");

    /* 就近认地名：三个真坐标，一个反例 */
    const G = win.__ylzsGeo;
    ok(r, !!G && typeof G.match === "function", "认地名的算法挂在页面上（可单独验）");
    const zz = G && G.match(34.8001, 113.6605);
    ok(r, zz && zz.label === "金水区" && zz.city === "郑州市",
       "郑州金水区的坐标 → 「金水区 / 郑州市」（实：" + (zz && zz.label) + "）");
    const ljz = G && G.match(31.2397, 121.5036);
    ok(r, ljz && ljz.label === "陆家嘴" && ljz.city === "上海市",
       "上海陆家嘴的坐标 → 「陆家嘴 / 上海市」（实：" + (ljz && ljz.label) + "）");
    /* 徐家汇商圈与徐汇区几乎同一个点，会认成「徐家汇」（对的那一级），
       所以换长宁来验「区县这一级真的会用到」。 */
    const cn = G && G.match(31.2204, 121.4246);
    ok(r, cn && cn.label === "长宁区", "上海长宁的坐标 → 「长宁区」（实：" + (cn && cn.label) + "）");
    const far = G && G.match(31.10, 121.60);
    ok(r, !far || far.lv !== "spot", "离得远就不硬凑街道名（宁可只说市，也不把别处说成陆家嘴）");
    ok(r, !G || !G.match(0, 0), "南极那种地方认不出就返回空（不许编一个地名）");
  });

  /* 有缓存定位：两档按钮直接叫地名，并把当前定位写出来 */
  const GEO_ZZ = {
    ylzs_geo: JSON.stringify({ lat: 34.8001, lng: 113.6605, label: "金水区",
                               city: "郑州市", prov: "河南省", lv: "area", at: Date.now() }),
  };
  await run("community.html", async (doc, win, r) => {
    ok(r, doc.getElementById("regionName").textContent === "全国",
       "定位过也还是默认全国（用户要的默认值，不跟着上次记忆跑）");
    const cb = doc.querySelector('#regions button[data-level="community"]');
    const ct = doc.querySelector('#regions button[data-level="city"]');
    ok(r, cb.textContent === "金水区", "第二档改成「金水区」（实：" + cb.textContent + "）");
    ok(r, ct.textContent === "郑州市", "第三档改成「郑州市」（实：" + ct.textContent + "）");
    const line = doc.getElementById("locLine").textContent;
    ok(r, /河南省郑州市金水区/.test(line), "当前定位写成「河南省郑州市金水区」（实：" + line + "）");
    ok(r, /就近认的/.test(line), "说明这是就近认的，不吹成精确定位");
  }, null, GEO_ZZ);

  await run("community.html", async (doc, win, r) => {
    const cb = doc.querySelector('#regions button[data-level="community"]');
    cb.click();
    await wait(80);
    const nm = doc.getElementById("regionName").textContent;
    ok(r, nm === "金水区", "点「金水区」之后左上角就写「金水区」（实：" + nm + "）");
    ok(r, cb.getAttribute("aria-pressed") === "true", "弹层里选中的变成它");
    ok(r, doc.getElementById("sheetRegion").classList.contains("on") === false,
       "选完弹层自己收起来");
    ok(r, /level=community/.test(String(win.__lastFetchUrl || "")),
       "真按「本区域」去取数（不是换了字还看全国，实：" + win.__lastFetchUrl + "）");
  }, null, GEO_ZZ);

  /* ══ 发帖字数：标题 16、正文 1000（2026-12-14）══ */
  await run("post-new.html", async (doc, win, r) => {
    const t = doc.getElementById("ttl");
    const c = doc.getElementById("ctt");
    ok(r, t.getAttribute("maxlength") === "16", "标题框上有 maxlength=16");
    ok(r, c.getAttribute("maxlength") === "1000", "正文框上有 maxlength=1000");
    ok(r, !!doc.getElementById("ttlCnt") && !!doc.getElementById("cttCnt"), "两个框都有字数提示位");

    /* 平时不露头：才写两个字就挂「2/16」，他会先数格子不敢写 */
    t.value = "买药";
    t.dispatchEvent(new win.Event("input", { bubbles: true }));
    await wait(10);
    ok(r, doc.getElementById("ttlCnt").hidden === true, "才写两个字时不显示计数");

    t.value = "一二三四五六七八九十一二三四五";     // 15 字
    t.dispatchEvent(new win.Event("input", { bubbles: true }));
    await wait(10);
    const tc = doc.getElementById("ttlCnt");
    ok(r, tc.hidden === false, "写到 15 个字，计数才出来");
    ok(r, /15\/16/.test(tc.textContent), "计数是 15/16（实：" + tc.textContent + "）");
    ok(r, !tc.classList.contains("full"), "还没到顶，不变红");

    /* 绕过 maxlength 塞 17 个字（粘贴 / 旧草稿 / 输入法），发之前必须拦住 */
    t.value = "一二三四五六七八九十一二三四五六七";   // 17 字
    c.value = "正文四个字";
    doc.getElementById("toPrev").click();
    await wait(40);
    ok(r, doc.getElementById("ed").hidden === false, "标题 17 字：不许进预览，停在编辑态");
    ok(r, doc.getElementById("pv").hidden === true, "预览那屏没被打开");

    /* 正文超 1000 字也拦 */
    t.value = "标题";
    c.value = "字".repeat(1001);
    doc.getElementById("toPrev").click();
    await wait(40);
    ok(r, doc.getElementById("pv").hidden === true, "正文 1001 字：也不许进预览");

    /* 正好 1000 字要放行 —— 只测「拦得住」会把上限做成 999 也算过 */
    c.value = "字".repeat(1000);
    doc.getElementById("toPrev").click();
    await wait(40);
    ok(r, doc.getElementById("pv").hidden === false, "正文正好 1000 字：能进预览");
  });

  let bad = 0;
  for (const r of results) {
    console.log("\n=== " + r.file + " ===");
    r.pass.forEach((m) => console.log("  OK   " + m));
    r.fail.forEach((m) => console.log("  FAIL " + m));
    r.errors.forEach((e) => console.log("  JS异常 " + e));
    bad += r.fail.length + r.errors.length;
  }
  console.log("\n合计失败 " + bad + " 项");
  process.exit(bad ? 1 : 0);
})();
