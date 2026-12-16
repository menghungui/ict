/**
 * 小智 · 主页面 + 通话页
 *
 * 两屏，一屏一件事：
 *   首页  —— 一颗大按钮「点击开始说话」。老人在这一屏不用做任何选择。
 *   通话页 —— 点下去就进来，像接了个电话：一张脸、一行状态、一条会弯的波形、
 *             底下三颗键（挂断 / 小窗 / 再讲一遍）。进来小智先自己把三颗键讲一遍。
 *
 * 2026-11-22 改动（用户实机反馈后定的）：
 *   · 「陪我去办」→「小智陪伴」→「点击开始说话」。越改越像动作，不像产品名，
 *     「陪伴」两个字他懂。
 *   · 删掉「就说一句」。那颗键的意思是「按一下、说一句、结束」，
 *     跟通话页「一直连着听」是两套东西，摆在一起只会让老人以为要按。
 *   · 通话从首页一颗按钮直接把整屏占满，不再一按就缩成小窗——
 *     豆包那种打电话：先满屏说话，想边看微信边聊再点「小窗」缩下去。
 *   · 小窗起来的时候，小智先说自己是干什么的、举一个缴费的例子。
 *
 * 设计约束（都是前面几轮定死的）：
 *   · 一个页面上主按钮只有一个，字号大、间距大，老人不需要找
 *   · 出错一律说人话，不显示错误码堆栈
 *   · 小窗里一条气泡最多 14 字，长句由 pieces() 切开
 *   · 屏幕上的数字用阿拉伯数字，喇叭里念中文读法（由后端 speak_text 保证）
 *
 * 2026-11-20：听说时序从本页搬到 voice/Call.ets。本页只剩「接 UI」和「开关」，
 * 免得以后改通话节奏还要在页面里翻。
 *
 * 配色跟 H5 那 11 个页面统一：纸底、墨字、暖橘只给主按钮。
 * 老人从微信里点进来，视觉上要是同一个东西。
 */
import { common, abilityAccessCtrl, Permissions } from '@kit.AbilityKit';
import { PipManager } from '../pip/PipManager';
import { Call, CallState } from '../voice/Call';
import { BgTask } from '../sys/BgTask';
import { History, Line } from '../data/History';
import { Consent } from '../data/Consent';
import { Typeface } from '../data/Typeface';

/** CallState → 小窗状态位。两侧编号故意一致，这里显式写出来是为了不让它们耦合。 */
function toPipMode(s: CallState): number {
  if (s === CallState.Listening) {
    return 1;
  }
  if (s === CallState.Thinking) {
    return 2;
  }
  if (s === CallState.Speaking) {
    return 3;
  }
  return 0;
}

function sleep(ms: number): Promise<void> {
  return new Promise<void>((done: () => void) => {
    setTimeout(done, ms);
  });
}

const C_BG: string = '#F6F1E2';        // 纸底
const C_CARD: string = '#FFFDF6';      // 卡面
const C_INK: string = '#1E1E1E';       // 墨字
const C_INK2: string = '#4A4A44';      // 次字
const C_LINE: string = '#1E1E1E';      // 墨边
const C_BRAND: string = '#C15B33';     // 暖橘，只给主按钮
const C_OK: string = '#3A6B52';        // 墨绿，只在「听着」时亮
const C_WARN: string = '#B26A00';
const C_HANG: string = '#A63F1E';      // 挂断，深红

/** 字号三档的下标。写成常量而不是就地 `[0,1,2]`：
 *  ForEach 的数据源每次 build 新建一个数组，会整块重绘 —— 点一下档位
 *  屏幕闪一下。常量是同一个引用，框架认得出「没变」。 */
const FS_LEVELS: number[] = [0, 1, 2];

/**
 * 进通话页时小智自己念的开场。**必须**把三颗键说清楚——
 * 老人第一次进来看见三个圆圈，不问是不会点的。
 * 控制在 40 字上下（约 12 秒），再长他会走神。
 */
const INTRO: string =
  '我是小智，陪您说话的。您直接说，不用按键。' +
  '下面红的挂断，中间小窗，右边再讲一遍。我等您说。';

/**
 * 小窗起来时念的那段（老人点「小窗」缩下去之后）。
 * 用户明确要求：进小窗要自我介绍能干什么，并给一个具体例子。
 */
const INTRO_PIP: string =
  '我在小窗里陪着您。缴电费、挂号、叫车，卡在哪一步就问我。' +
  '比如您说「这个键是干啥的」，我就给您讲。';


@Entry
@Component
struct Index {
  @State status: string = '';
  @State note: string = '';
  @State said: string = '';
  @State answer: string = '';
  /** 后端给的可点说法：老人说不出来时，点一下就等于说了这句。 */
  @State opts: string[] = [];
  /** 后端已经替老人做了的事（打 120 / 通知家属）。做了就必须让他看见。 */
  @State acts: string[] = [];
  @State running: boolean = false;
  /** true = 占满整屏的通话页；false = 首页。这两屏互斥，不同时在场。 */
  @State inTalk: boolean = false;
  @State callState: CallState = CallState.Idle;
  /** 说话的瞬时音量 0~100。波形条按它起伏。 */
  @State wave: number = 0;
  /** 呼吸相位，只在「我在听」时走。没人说话时波形也要轻轻动，否则像死机。 */
  @State breath: number = 0;
  /** 首页那段聊天记录。倒序：最新一条在最上面，往下翻是更早的。 */
  @State hist: Line[] = [];
  /**
   * 听什么话。默认 `auto`：先按普通话认，认不出来再依次试四川话、粤语、上海话。
   * 老人不需要在任何地方选语言 —— 他一张嘴我们就该听懂。
   * 这里只影响「听」，不影响「说」：播报只有普通话音色，这条改不了。
   */
  @State dialect: string = 'auto';

  // ── 同意与字号（2026-12-07）────────────────────────────────
  /**
   * 语言层显示哪一屏：
   *   0 不显示 ／ 1 首启征得同意 ／ 2 同意之后回来看隐私说明
   * 用一个数而不是两个布尔，是为了保证「首启那一屏」和「重看那一屏」
   * 永远只有一个在场 —— 两个布尔迟早会出现两个都真、叠成一团的情况。
   */
  @State legal: number = 0;
  /** 他点了「我不同意」。这时不再收集，也不再放他进去说话。 */
  @State refused: boolean = false;
  /** 字号浮层开着没有。 */
  @State fsOpen: boolean = false;
  /** 0 标准 / 1 大 / 2 特大。只存档位，倍率由 Typeface 算。 */
  @State fsLevel: number = 1;
  /** 「忘掉手机里存的话」已经在等第二次确认。老人手滑点一下不该就删。 */
  @State wipeAsk: boolean = false;

  /**
   * 这一次运行里「他同意过了」。
   *
   * 单独记在内存里，而不是每次都去读磁盘：磁盘写失败时（权限、空间满），
   * 他明明点了同意，下一句一读还是 false —— 于是点了同意却开不了麦，
   * 屏幕上还说他没同意。内存这份跟着「层已经消失」走，两边不会互相打脸。
   */
  private agreedMemo: boolean = false;

  private call: Call = new Call();
  /** 上一句念白，给「再讲一遍」用。 */
  private lastSpeak: string = '';
  private breathTimer: number = -1;

  aboutToAppear(): void {
    const ctx = this.getUIContext().getHostContext() as common.UIAbilityContext;
    PipManager.get().init(ctx, this.getUIContext());
    History.init(ctx);
    this.refreshHist();

    /* 两个本地设置：同意过没有、字要多大（2026-12-07）。
       都要在首帧之前读出来 —— 晚一帧的话，老人会先看见一屏小字再跳成大字。 */
    Consent.init(ctx);
    Typeface.init(ctx);
    this.fsLevel = Typeface.level();
    this.agreedMemo = Consent.agreed();
    /* 三岔：同意过 → 不显示；明确拒绝过 → 先不挡他（点主按钮时再弹）；
       从没表过态 → 首启就弹。拒绝过还每次堵一屏，他会以为 App 坏了。 */
    if (this.agreedMemo) {
      this.legal = 0;
    } else if (Consent.refused()) {
      this.legal = 0;
    } else {
      this.legal = 1;
    }

    // 三处回调全部接到页面上。通话节奏在 Call 里，页面只负责显示。
    this.call.hooks.state = (s: CallState, hint: string) => {
      this.callState = s;
      if (hint.length > 0) {
        this.status = hint;
      }
      // 小窗底部那行状态跟着变 —— 老人切到微信后只能看小窗
      PipManager.get().setMode(toPipMode(s));
    };
    this.call.hooks.heard = (text: string) => {
      this.said = text;
      PipManager.get().sayMine(text);
      // 老人说的话也要留档，回家想再看一遍就靠这个
      History.add('me', text);
      this.refreshHist();
    };
    this.call.hooks.reply = (show: string, speak: string, list: string[]) => {
      this.answer = show;
      this.lastSpeak = speak;
      History.add('ai', show);
      this.refreshHist();
      // 气泡按短句往小窗里推；不 await，念白和推气泡各走各的
      this.pushPieces(list);
    };
    this.call.hooks.ended = (why: string) => {
      this.status = why;
      this.running = false;
      this.callState = CallState.Idle;
      this.inTalk = false;
      // 小窗要关了，底部那句「正在转为文字」不能留给下一次通话
      PipManager.get().setHint('');
      this.stopBreath();
      this.finishCall();
    };
    /* 过渡提示：说完话到出字之间那一两秒，主页面和小窗都得说一句话。
       传空串表示这一轮结束了，小窗自己回落到「我在听」。 */
    this.call.hooks.stage = (t: string) => {
      if (t.length > 0) {
        this.status = t;
      }
      PipManager.get().setHint(t);
    };
    /* 说话的音量：小窗底部那条线跟着弯，通话页中间那条波形也跟着弯。 */
    this.call.hooks.level = (v: number) => {
      this.wave = v;
      PipManager.get().setLevel(v);
    };
    /* 后端给的可点说法 + 已经替老人做的事。两句不一样，别混在一起渲染。 */
    this.call.hooks.extras = (o: string[], a: string[]) => {
      this.opts = o;
      this.acts = a;
    };
    /* 小窗信号（2026-12-05）。只有「他自己答应了」才自动开 —— ask 不动作
       （问了等他说），no 也不动作（本来就没开）。
       判定全在后端：他答的那一个字算不算答应，由 social.py 的 _say_pip_yes
       整句等值判。端侧不判词，理由是「端侧词表和后端词表一旦不同，
       就会出现他说了要、屏幕上没开」——H5 那边已经栽过一次。 */
    this.call.hooks.pip = (sig: string) => {
      if (sig === 'yes') {
        this.openPip(true);
      }
    };
  }

  aboutToDisappear(): void {
    this.running = false;
    this.stopBreath();
    this.call.end();
  }

  /**
   * 波形呼吸。有人说话时靠 hooks.level 的真实音量跳；
   * 没人说话时靠这个相位做小幅起伏，让屏幕看起来是活的。
   * 只在通话页开着时跑，退出就停 —— 别在后台空转耗电。
   */
  private startBreath(): void {
    if (this.breathTimer !== -1) {
      return;
    }
    this.breathTimer = setInterval(() => {
      this.breath = (this.breath + 1) % 36;
    }, 90);
  }

  private stopBreath(): void {
    if (this.breathTimer !== -1) {
      clearInterval(this.breathTimer);
      this.breathTimer = -1;
    }
    this.breath = 0;
    this.wave = 0;
  }

  /**
   * 从磁盘读一遍聊天记录，倒序取最近 30 条。
   * 每次老人说完、小智答完都调它，首页那块跟着变。
   * 只取 30 条是因为 @State 数组越大重绘越慢，老人也翻不了那么多。
   */
  /**
   * 字号与行高的倍率（2026-12-07）。
   *
   * 本页所有字号都必须过这两个函数，不许再写裸数字：写一处裸数字，
   * 那一处就永远停在标准档，老人把字调到特大时它不动 —— 屏幕上
   * 大半变大、几处不变，看着像屏幕坏了。这一条有断言守着
   * （deploy/check_ets.py 会扫裸 fontSize 并判红）。
   *
   * 取整是为了让字落在整像素上：乘 1.15 之后会算出 41.399999 这种数，
   * 渲染时边缘发虚，老人看着像没对上焦。
   */
  private f(n: number): number {
    return Math.round(n * Typeface.rate(this.fsLevel));
  }

  /** 行高单独一个函数：以后若要让行距比字号多松一点，只改这里，不用碰 22 处调用。 */
  private h(n: number): number {
    return Math.round(n * Typeface.rate(this.fsLevel));
  }

  private refreshHist(): void {
    const all: Line[] = History.all();
    const out: Line[] = [];
    for (let i = all.length - 1; i >= 0 && out.length < 30; i--) {
      out.push(all[i]);
    }
    this.hist = out;
  }

  build() {
    Stack() {
      if (this.inTalk) {
        this.TalkView()
      } else {
        this.HomeView()
      }

      /* 说明层压在最上面（2026-12-07）。它挡的不是通话页，是「还没同意
         就想按按钮」这条路 —— 层是满屏不透明的，底下的主按钮摸不到。
         光靠叠层还不够，startTalk 开头还有一道判（见 startTalk），
         两道都在，删掉任何一道都不会静默放行。 */
      if (this.legal > 0) {
        this.LegalView()
      }

      if (this.fsOpen) {
        this.FsView()
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor(C_BG)
  }

  // =========================================================================
  // 首页 —— 一屏一件事：点「点击开始说话」开始说话
  // =========================================================================
  @Builder
  private HomeView() {
    Column() {
      Image($rawfile('xiaozhi.svg'))
        .width(140)
        .height(140)
        .objectFit(ImageFit.Contain)
        .margin({ top: 46 })

      Text('小智')
        .fontSize(this.f(36))
        .fontWeight(FontWeight.Bold)
        .fontColor(C_INK)
        .margin({ top: 14 })

      Text('陪您说说话，陪您办点事')
        .fontSize(this.f(18))
        .fontColor(C_INK2)
        .margin({ top: 6 })

      // 原来这里摆着四颗方言按钮（普通话/四川话/粤语/上海话）。
      // 2026-11-22 全撤了：老人不该先做一道「你说什么话」的题。
      // 现在默认 auto —— 先按普通话认，认不出再依次试三种方言（后端做）。
      // 腾出来的地方放聊天记录，他能翻回去看自己说过什么。

      this.HistView()

      // 整屏只有这一颗是大声的。
      // 键上直接写「点击开始说话」，不写产品名「小智陪伴」——
      // 老人看着「小智陪伴」四个字不知道按下去会发生什么，写动作他才敢按。
      Button('点击开始说话')
        .width('86%')
        .height(92)
        .fontSize(this.f(30))
        .fontWeight(FontWeight.Bold)
        .fontColor('#FFFFFF')
        .backgroundColor(C_BRAND)
        .borderRadius(16)
        .onClick(() => {
          this.startTalk();
        })

      // 只留这一句。方言已经自动识别（后端先普通话、认不出再试三种方言），
      // 老人不需要先做题，只需要知道「我说土话它也听得懂」，所以这句是给他放心的，
      // 不是给他解释技术的。
      Text('可自动识别方言，您放心说')
        .fontSize(this.f(18))
        .fontColor(C_INK2)
        .margin({ top: 14, bottom: 8 })

      /* 两个低调入口（2026-12-07）。做成小字带下划线的灰键，不做成按钮：
         首页的主按钮只能有一个，这两件是偶尔才用一次的。
         键上直接写「字太小」，不写「设置」—— 老人找的是「字」，
         不是「设置」这个词。 */
      Row({ space: 22 }) {
        Text('字太小？点这儿')
          .fontSize(this.f(15))
          .fontColor(C_INK2)
          .decoration({ type: TextDecorationType.Underline, color: C_INK2 })
          .onClick(() => {
            this.fsOpen = true;
          })
        Text('隐私说明')
          .fontSize(this.f(15))
          .fontColor(C_INK2)
          .decoration({ type: TextDecorationType.Underline, color: C_INK2 })
          .onClick(() => {
            this.legal = 2;
            this.refused = false;
          })
      }
      .margin({ bottom: this.status.length > 0 ? 10 : 26 })

      // 没开成（麦克风没同意、引擎打不开）要说人话，不要静默失败
      if (this.status.length > 0) {
        Text(this.status)
          .fontSize(this.f(16))
          .fontColor(C_WARN)
          .textAlign(TextAlign.Center)
          .padding({ left: 26, right: 26, bottom: 16 })
      }
    }
    .width('100%')
    .height('100%')
  }

  // =========================================================================
  // 说明层 —— 首启征得同意 ／ 同意之后回来重看
  //
  // 为什么要这一屏：我方开话筒、还存他的糖尿病和家里人的情况，
  // 属于敏感个人信息。华为应用市场上架的硬要求是「首次使用前单独告知
  // 并取得同意，拒绝后不得继续收集」。原来装上去直接要权限，一条告知
  // 都没有，这一条审核会打回。
  //
  // 写法上的三条约束（都不是文风问题，是会不会被当成假话的问题）：
  //   ① 只写我们真的做了的事。录音不落盘（Recorder 只把声音转 base64
  //      发去识别，没有一行写文件），所以敢写「不存录音」；
  //      但我方确实存文字（History 存手机、会话存服务器），必须写明。
  //   ② 不写「只有您自己能看到」这种绝对话 —— 服务器上就是有，
  //      改写「不给家里人看、不拿给别人」，这才是我们真能保证的。
  //   ③ 承诺「能删」就必须真给一颗能删的键。下面那颗「忘掉」调的是
  //      History.clear()，真清空，不是打个标记藏起来。
  // =========================================================================
  @Builder
  private LegalView() {
    Column() {
      if (this.refused) {
        this.RefuseView()
      } else {
        Scroll() {
          Column({ space: 16 }) {
            Text(this.legal === 2 ? '隐私说明' : '先跟您说一声')
              .fontSize(this.f(26))
              .fontWeight(FontWeight.Bold)
              .fontColor(C_INK)
              .width('100%')

            this.para('我要听见您说话，得用手机上的话筒。您按了「点击开始说话」，' +
              '我才开话筒；一按「挂断」就关。这段声音只当场认成字，不在手机里存录音。')

            this.para('认出来的字会送到我这边的服务器上。我只记两样：您的身子情况，' +
              '比方说您有糖尿病；还有您家里人的情况，比方说闺女多久来一回。')

            this.para('这些字存在两个地方：手机里一份，就是首页那栏「说过的话」，' +
              '最多留三百句；服务器上一份，一次说话留一天，身子和家里人这两样' +
              '最多留三十天，到期我自己清。')

            this.para('您说的话不会给您的家里人看，也不会拿给别人。' +
              '这一条是写死的，不是能改的设置项。')

            this.para(this.legal === 2
              ? '手机里那份，您现在就能删：下面那颗「忘掉手机里存的话」，点两下就真删了。'
              : '手机里那份，回头在「隐私说明」里能删干净。')
          }
          .width('100%')
          .padding({ left: 26, right: 26, top: 44, bottom: 20 })
          .alignItems(HorizontalAlign.Start)
        }
        .layoutWeight(1)
        .width('100%')
        .align(Alignment.Top)
        .scrollBar(BarState.Auto)

        Column({ space: 6 }) {
          Button(this.legal === 2 ? '知道了' : '同意，开始用')
            .width('100%')
            .height(this.f(72))
            .fontSize(this.f(24))
            .fontWeight(FontWeight.Bold)
            .fontColor('#FFFFFF')
            .backgroundColor(C_BRAND)
            .borderRadius(14)
            .onClick(() => {
              this.onAgree();
            })

          if (this.legal === 1) {
            Text('我不同意')
              .fontSize(this.f(17))
              .fontColor(C_INK2)
              .padding(12)
              .onClick(() => {
                this.refused = true;
                this.wipeAsk = false;
                // 记下来：下次打开不主动挡他，只在真要点「开始说话」时再问
                Consent.setRefused();
              })
          } else {
            Text(this.wipeAsk ? '真删？再点一下' : '忘掉手机里存的话')
              .fontSize(this.f(17))
              .fontColor(this.wipeAsk ? C_HANG : C_INK2)
              .padding(12)
              .onClick(() => {
                this.onWipe();
              })
          }
        }
        .width('100%')
        .padding({ left: 26, right: 26, top: 8, bottom: 26 })
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor(C_BG)
  }

  /** 他点了不同意。这一屏只能说我们真的会怎么做，不许劝、不许吓。 */
  @Builder
  private RefuseView() {
    Column({ space: 18 }) {
      Text('好，那我先不听您说话')
        .fontSize(this.f(26))
        .fontWeight(FontWeight.Bold)
        .fontColor(C_INK)

      this.para('您没点同意，我就不开话筒，也不把您说的话送出去 —— ' +
        '不然就成了背着您做事。')

      this.para('想用的时候，点下面这颗键，我再问您一次。')

      Button('再看看刚才那段话')
        .width('100%')
        .height(this.f(72))
        .fontSize(this.f(22))
        .fontWeight(FontWeight.Bold)
        .fontColor(C_INK)
        .backgroundColor(C_CARD)
        .borderWidth(2)
        .borderColor(C_LINE)
        .borderRadius(14)
        .margin({ top: 10 })
        .onClick(() => {
          this.refused = false;
        })
    }
    .width('100%')
    .padding({ left: 26, right: 26 })
    .justifyContent(FlexAlign.Center)
    .alignItems(HorizontalAlign.Start)
  }

  @Builder
  private para(t: string) {
    Text(t)
      .fontSize(this.f(18))
      .lineHeight(this.h(29))
      .fontColor(C_INK)
      .width('100%')
  }

  private onAgree(): void {
    if (this.legal === 2) {
      // 重看那一屏：只是关掉，不重复写盘
      this.legal = 0;
      this.wipeAsk = false;
      return;
    }
    Consent.setAgreed();
    // 不管磁盘写没写成功，这一次运行都算同意过 —— 否则他点了同意却开不了麦
    this.agreedMemo = true;
    this.legal = 0;
  }

  /**
   * 忘掉手机里存的话。两下才真删：
   * 第一下把字变成「真删？再点一下」，第二下才动手。
   * 老人手抖，一下就当删，他会把想留着的话一起弄没。
   */
  private onWipe(): void {
    if (!this.wipeAsk) {
      this.wipeAsk = true;
      return;
    }
    History.clear();
    this.refreshHist();
    this.wipeAsk = false;
    this.getUIContext().getPromptAction().showToast({ message: '手机里那些话删了', duration: 2500 });
  }

  // =========================================================================
  // 字号浮层 —— 三档，点一下整屏立刻变
  // =========================================================================
  @Builder
  private FsView() {
    Column() {
      Column({ space: 14 }) {
        Text('字要多大')
          .fontSize(this.f(24))
          .fontWeight(FontWeight.Bold)
          .fontColor(C_INK)

        Text('现在选的是「' + Typeface.label(this.fsLevel) + '」')
          .fontSize(this.f(16))
          .fontColor(C_INK2)

        Row({ space: 10 }) {
          ForEach(FS_LEVELS, (i: number) => {
            Button(Typeface.label(i))
              .layoutWeight(1)
              .height(this.f(72))
              .fontSize(this.f(22))
              .fontWeight(i === this.fsLevel ? FontWeight.Bold : FontWeight.Normal)
              .fontColor(i === this.fsLevel ? '#FFFFFF' : C_INK)
              .backgroundColor(i === this.fsLevel ? C_BRAND : C_CARD)
              .borderWidth(i === this.fsLevel ? 0 : 2)
              .borderColor(C_LINE)
              .borderRadius(12)
              .onClick(() => {
                this.fsLevel = i;
                Typeface.setLevel(i);
              })
          }, (i: number) => i.toString())
        }
        .width('100%')

        Button('就这个，关掉')
          .width('100%')
          .height(this.f(64))
          .fontSize(this.f(21))
          .fontWeight(FontWeight.Bold)
          .fontColor(C_INK)
          .backgroundColor(C_CARD)
          .borderWidth(2)
          .borderColor(C_LINE)
          .borderRadius(14)
          .margin({ top: 4 })
          .onClick(() => {
            this.fsOpen = false;
          })
      }
      .width('88%')
      .padding({ left: 22, right: 22, top: 24, bottom: 24 })
      .backgroundColor(C_CARD)
      .borderRadius(20)
      .borderWidth(2)
      .borderColor(C_LINE)
    }
    .width('100%')
    .height('100%')
    .justifyContent(FlexAlign.Center)
    .backgroundColor('#77000000')
  }

  // =========================================================================
  // 聊天记录 —— 删掉方言那四格空出来的地方
  // 最新一条在最上面，往下滑是更早的。老人想不起上回说到哪儿，翻这个。
  // =========================================================================
  @Builder
  private HistView() {
    Column() {
      Row() {
        Text('说过的话')
          .fontSize(this.f(15))
          .fontColor(C_INK2)
        Blank()
      }
      .width('88%')
      .padding({ top: 18, bottom: 8 })

      if (this.hist.length === 0) {
        Text('您跟我说过的每一句话，都记在这儿')
          .fontSize(this.f(15))
          .fontColor('#8A8477')
          .textAlign(TextAlign.Center)
          .width('88%')
          .padding({ top: 18, bottom: 18 })
      } else {
        Scroll() {
          Column({ space: 10 }) {
            ForEach(this.hist, (b: Line) => {
              Row() {
                if (b.who === 'me') {
                  Blank()
                }
                Text(b.text)
                  .fontSize(this.f(17))
                  .lineHeight(this.h(25))
                  .fontColor(b.who === 'me' ? '#FFFFFF' : C_INK)
                  .backgroundColor(b.who === 'me' ? '#B26A4A' : C_CARD)
                  .borderWidth(b.who === 'me' ? 0 : 1)
                  .borderColor('#D8D0BC')
                  .borderRadius(12)
                  .padding({ left: 14, right: 14, top: 10, bottom: 10 })
                  .constraintSize({ maxWidth: '80%' })
                if (b.who !== 'me') {
                  Blank()
                }
              }
              .width('100%')
            }, (b: Line, i: number) => i.toString() + '_' + b.ts.toString())
          }
          .width('100%')
          .padding({ bottom: 6 })
        }
        .width('88%')
        .layoutWeight(1)
        .scrollable(ScrollDirection.Vertical)
        .scrollBar(BarState.Auto)
        .edgeEffect(EdgeEffect.Spring)
      }
    }
    .width('100%')
    .layoutWeight(1)
  }

  // =========================================================================
  // 通话页 —— 满屏，像接了个电话。进来小智先自己把三颗键讲一遍
  // =========================================================================
  @Builder
  private TalkView() {
    Column() {
      // 顶上这句是「连着」的证据。老人在通话里最怕的是「不知道还通不通」
      Row({ space: 8 }) {
        Row()
          .width(10)
          .height(10)
          .borderRadius(5)
          .backgroundColor(this.dotColor())
        Text(this.callState === CallState.Idle ? '还没连上' : '通话中')
          .fontSize(this.f(16))
          .fontColor(C_INK2)
          .fontWeight(FontWeight.Medium)
      }
      .width('100%')
      .padding({ left: 24, right: 24, top: 16 })

      Blank().layoutWeight(1)

      // 脸。说话时光晕变暖，老人不用读字就知道它在不在
      Column() {
        Image($rawfile('xiaozhi.svg'))
          .width(146)
          .height(146)
          .objectFit(ImageFit.Contain)
      }
      .width(190)
      .height(190)
      .justifyContent(FlexAlign.Center)
      .borderRadius(95)
      .backgroundColor(this.faceHalo())

      Text(this.status)
        .fontSize(this.f(26))
        .fontWeight(FontWeight.Medium)
        .fontColor(C_INK)
        .textAlign(TextAlign.Center)
        .padding({ left: 22, right: 22 })
        .margin({ top: 16 })

      // 波形：一开口就弯；没人说话时轻轻起伏，不是一根死棍。
      // 这里必须一根一根写，不能用 ForEach：ForEach 只认数组变化，
      // 数组没变就不会重画子组件，高度会定在第一次算出来的那个值。
      Row({ space: 4 }) {
        this.waveBar(0)
        this.waveBar(1)
        this.waveBar(2)
        this.waveBar(3)
        this.waveBar(4)
        this.waveBar(5)
        this.waveBar(6)
        this.waveBar(7)
        this.waveBar(8)
        this.waveBar(9)
        this.waveBar(10)
        this.waveBar(11)
        this.waveBar(12)
        this.waveBar(13)
        this.waveBar(14)
      }
      .height(54)
      .justifyContent(FlexAlign.Center)
      .margin({ top: 10 })

      if (this.note.length > 0) {
        Text(this.note)
          .fontSize(this.f(14))
          .fontColor(C_WARN)
          .textAlign(TextAlign.Center)
          .padding({ left: 24, right: 24 })
      }

      Blank().layoutWeight(1)

      // ── 刚才说了什么、小智答了什么 ─────────────────────────
      if (this.said.length > 0) {
        Text('您说：' + this.said)
          .fontSize(this.f(17))
          .fontColor(C_INK2)
          .textAlign(TextAlign.Center)
          .maxLines(2)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .padding({ left: 24, right: 24, bottom: 8 })
      }
      if (this.answer.length > 0) {
        Text(this.answer)
          .fontSize(this.f(20))
          .fontColor(C_INK)
          .lineHeight(this.h(30))
          .textAlign(TextAlign.Center)
          .maxLines(4)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .padding({ left: 24, right: 24, bottom: 10 })
      }

      // 已经替老人做了的事。做了就必须让他看见，否则他会自己再拨一次
      if (this.acts.length > 0) {
        Column({ space: 8 }) {
          ForEach(this.acts, (s: string) => {
            Row({ space: 8 }) {
              Text('✓')
                .fontSize(this.f(17))
                .fontColor('#FFFFFF')
                .fontWeight(FontWeight.Bold)
              Text(s)
                .fontSize(this.f(19))
                .fontColor('#FFFFFF')
                .fontWeight(FontWeight.Medium)
            }
            .padding({ left: 18, right: 18, top: 10, bottom: 10 })
            .backgroundColor(C_HANG)
            .borderRadius(12)
          }, (s: string) => s)
        }
        .width('88%')
        .padding({ bottom: 10 })
      }

      // 说不出来就点：后端给的说法，点一下等于说了这句
      if (this.opts.length > 0) {
        Flex({ wrap: FlexWrap.Wrap, justifyContent: FlexAlign.Center }) {
          ForEach(this.opts, (s: string) => {
            Button(s)
              .fontSize(this.f(18))
              .height(50)
              .margin(4)
              .padding({ left: 18, right: 18 })
              .backgroundColor(C_CARD)
              .fontColor(C_INK)
              .borderWidth(1)
              .borderColor(C_LINE)
              .borderRadius(25)
              .onClick(() => {
                this.askByText(s);
              })
          }, (s: string) => s)
        }
        .width('92%')
        .padding({ bottom: 10 })
      }

      // ── 三颗键。每颗下面一行小字，老人不用猜 ────────────────
      Row({ space: 10 }) {
        Column({ space: 8 }) {
          Button('挂断')
            .width('100%')
            .height(84)
            .fontSize(this.f(23))
            .fontWeight(FontWeight.Bold)
            .fontColor('#FFFFFF')
            .backgroundColor(C_HANG)
            .borderRadius(14)
            .onClick(() => {
              this.stopTalk();
            })
          Text('说完就结束')
            .fontSize(this.f(13))
            .fontColor(C_INK2)
        }
        .layoutWeight(1)

        Column({ space: 8 }) {
          Button('小窗')
            .width('100%')
            .height(84)
            .fontSize(this.f(23))
            .fontWeight(FontWeight.Bold)
            .fontColor(C_INK)
            .backgroundColor(C_CARD)
            .borderWidth(2)
            .borderColor(C_LINE)
            .borderRadius(14)
            .onClick(() => {
              this.openPip();
            })
          Text('去微信也能说')
            .fontSize(this.f(13))
            .fontColor(C_INK2)
        }
        .layoutWeight(1)

        Column({ space: 8 }) {
          Button('再讲')
            .width('100%')
            .height(84)
            .fontSize(this.f(23))
            .fontWeight(FontWeight.Bold)
            .fontColor(C_INK)
            .backgroundColor(C_CARD)
            .borderWidth(2)
            .borderColor(C_LINE)
            .borderRadius(14)
            .onClick(() => {
              this.replay();
            })
          Text('没听清，再说一遍')
            .fontSize(this.f(13))
            .fontColor(C_INK2)
        }
        .layoutWeight(1)
      }
      .width('92%')
      .padding({ top: 8, bottom: 24 })
    }
    .width('100%')
    .height('100%')
  }

  @Builder
  private waveBar(i: number) {
    Column()
      .width(5)
      .height(this.barH(i))
      .borderRadius(3)
      .backgroundColor(this.callState === CallState.Idle ? '#CFC7B4' : C_BRAND)
  }

  /**
   * 每根波形条的高度。
   * 包络用 sin(π·i/(n-1))：两端钉死、中间最高，像被拨动的弦；
   * 直接给同一高度会变成"整排一起平移"，看着像加载条，不像人在说话。
   * 有真实音量就按音量，没有就用呼吸相位兜住 —— 静音时也不能是一根死棍。
   */
  private barH(i: number): number {
    const n: number = 15;
    const env: number = Math.sin(Math.PI * (i + 0.5) / n);
    const live: number = Math.min(100, this.wave) / 100;
    const idle: number = (Math.sin((this.breath + i * 2.4) * Math.PI / 18) + 1) / 2 * 0.26;
    const amp: number = Math.max(live, idle);
    return 8 + env * amp * 42;
  }

  /** 脸底下的光晕。听＝淡绿，说＝淡橘，等＝米灰。整体都很浅，不抢脸。 */
  private faceHalo(): string {
    if (this.callState === CallState.Listening) {
      return '#E9EFE5';
    }
    if (this.callState === CallState.Speaking) {
      return '#F8E8DE';
    }
    return '#F0EBDD';
  }

  private dotColor(): string {
    if (this.callState === CallState.Listening) {
      return C_OK;
    }
    if (this.callState === CallState.Speaking) {
      return C_BRAND;
    }
    return '#9A9488';
  }
  // -------------------------------------------------------------------------
  // 通话：进满屏页 → 一直连着听 → 想缩下去点「小窗」
  // -------------------------------------------------------------------------
  private async startTalk(): Promise<void> {
    const ctx = this.getUIContext().getHostContext() as common.UIAbilityContext;
    if (this.running) {
      return;
    }

    /* 第二道闸（2026-12-07）：没点过同意，绝不开麦。
       上面那层已经挡住了按钮，这里守的是「以后有人把层删了、或者改成
       可穿透」。两道判都在，删掉一道都还有另一道拦着。 */
    if (!this.agreedMemo) {
      this.legal = 1;
      this.refused = false;
      return;
    }

    const mic: boolean = await this.askMic(ctx);
    if (!mic) {
      this.status = '麦克风没同意，说话我听不见';
      return;
    }

    this.said = '';
    this.answer = '';
    this.opts = [];
    this.acts = [];
    this.lastSpeak = '';
    this.running = true;
    this.inTalk = true;
    this.startBreath();

    // 前台先把录音挂成长时任务，之后切微信、缩小窗都不会被系统掐掉
    this.note = await BgTask.begin(ctx);

    // 开场：小智先出声，顺便把三颗键讲一遍。这段走 Call 的问候，
    // 念完自动进听 —— 老人不需要再点任何东西。
    const e: string = await this.call.begin(INTRO, this.dialect);
    if (e.length > 0) {
      this.status = e;
      this.running = false;
      this.inTalk = false;
      this.stopBreath();
      await this.finishCall();
    }
  }

  /** 缩成小窗。老人要边看微信边聊的时候点它。
   *
   * auto=true 是「他自己答应的」（后端给了 pip=yes），不是我们替他开的：
   * 他说「我不会挂号」→ 我们问「要不要把小窗开在旁边」→ 他答「要」。
   * 这一路上他自己点了头，所以自动开不算越界。
   * 自动开的时候不念 INTRO_PIP —— 后端那句「这就开，您点一步我念一句」
   * 已经把话说了，再念一遍就成了两句客套话。
   */
  private async openPip(auto: boolean = false): Promise<void> {
    /* 2026-12-11 晚：`auto` 那条路不再要求通话开着。
       老人可能在「一句一问」的模式下答应开小窗（他刚在办事流程里说了「要」），
       那时 running 是假，原来会被这里挡掉 —— 屏幕上一句「先点点击开始说话」，
       而他刚才明明已经答应过了。手动点那颗键仍然要求通话开着：
       那条路开完要念一段「小窗能干什么」，没通话对象就没地方念。 */
    if (!this.running && !auto) {
      this.status = '先点「点击开始说话」，再说一句，然后才缩小窗';
      return;
    }
    const r: string = await PipManager.get().start();
    if (r.startsWith('失败')) {
      // 画中画被系统关了、或这台机器不支持 —— 原因直接显示在通话页上。
      // 这里尤其不能吞：老人刚答过「要」，屏幕上必须说清为什么没开成，
      // 否则他以为开了，切到微信找不到人，会以为我们骗他。
      this.status = r;
      return;
    }
    this.status = '我在小窗里，您去微信也能喊我';
    if (!auto) {
      // 他手动点的那颗键：他还没被告知过小窗能干什么，得念一遍
      await this.call.aside(INTRO_PIP);
    }
  }

  /** 没听清就点它：把上一句原话再说一遍，不用老人重新说一遍问题。 */
  private replay(): void {
    if (this.lastSpeak.length === 0) {
      this.status = '我还没说话呢，您先说一句';
      return;
    }
    this.call.aside(this.lastSpeak);
  }

  private async stopTalk(): Promise<void> {
    if (!this.running) {
      this.inTalk = false;
      return;
    }
    // 自己按的挂断不用留话；回到首页就该是干净的
    this.status = '';
    this.running = false;
    this.callState = CallState.Idle;
    this.inTalk = false;
    this.stopBreath();
    await this.call.end();
    await this.finishCall();
  }

  /** 关小窗、退长时任务。挂断的三条路（说再见 / 自己按 / 长时间没人说话）都走这里。 */
  private async finishCall(): Promise<void> {
    const ctx = this.getUIContext().getHostContext() as common.UIAbilityContext;
    await BgTask.end(ctx);
    await PipManager.get().stop();
  }

  /**
   * 老人说不出来时点胶囊 = 他说了这句话。
   * 交给 Call 走完整的一轮问答：麦克风先掐掉再问，否则小智念答复时
   * 麦还开着，会把它自己的声音录进去再发一次，开始自问自答。
   */
  private askByText(t: string): void {
    this.opts = [];
    this.acts = [];
    this.call.askText(t);
  }

  /** 短句往小窗里推，节奏 720ms —— 比念白快，老人可以先看完再听。 */
  private async pushPieces(list: string[]): Promise<void> {
    for (let i = 0; i < list.length; i++) {
      PipManager.get().say(list[i]);
      await sleep(720);
    }
  }

  private async askMic(ctx: common.UIAbilityContext): Promise<boolean> {
    try {
      const mgr: abilityAccessCtrl.AtManager = abilityAccessCtrl.createAtManager();
      const ps: Permissions[] = ['ohos.permission.MICROPHONE'];
      const grant = await mgr.requestPermissionsFromUser(ctx, ps);
      return grant.authResults.length > 0 && grant.authResults[0] === 0;
    } catch (err) {
      return false;
    }
  }
}
