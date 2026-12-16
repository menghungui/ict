/**
 * 通话状态机。
 *
 * 这是「语音通话」和「对讲机」的区别所在。对讲机是：按一下、说一句、松手。
 * 通话是：一直连着，听 → 想 → 说 → 再听，中间不用碰屏幕。
 *
 * 但不能真「全双工」：
 *   系统 TTS 是外放的，一边播一边开麦，麦克风必然录到小智自己的声音，
 *   再被识别成文字发回后端 → 小智开始跟自己对话，越说越乱。
 *   所以固定三态轮转，说话期间闭麦。老人想打断就等这一句念完（一般 3–8 秒），
 *   或者按首页的「不陪了」。这是物理约束，不是偷懒。
 *
 * 三个态对应屏幕上三句话：
 *   听   →「我在听，您说」        （麦克风开着）
 *   想   →「我想一下」            （网络往返，通常 0.3–1.5 秒）
 *   说   →「我在说，您听」        （闭麦，念完自动回到听）
 *
 * 页面只做两件事：把 hooks 接到 UI 上，以及在不想听了的时候调 end()。
 * 听说的时序、失败重试、什么时候挂断，全在这个文件里，页面不掺和。
 */
import { Api, Turn, pieces } from '../net/Api';
import { Asr, CloudAsr, Tts, Heard, Ear, sleep } from './Voice';
import { History } from '../data/History';

export enum CallState {
  Idle = 0,
  Listening = 1,
  Thinking = 2,
  Speaking = 3
}

/**
 * 状态文字。老人不看状态机，看的是这一句。
 * 每句都不超过 9 个字，小窗一行放得下。
 */
export function hintOf(s: CallState): string {
  if (s === CallState.Listening) {
    return '我在听，您说';
  }
  if (s === CallState.Thinking) {
    return '我想一下';
  }
  if (s === CallState.Speaking) {
    return '我在说，您听';
  }
  return '';
}

/** 页面挂进来的回调。全部有默认空实现，页面漏接一个也不会崩。 */
export class CallHooks {
  state: (s: CallState, hint: string) => void = (s: CallState, hint: string) => {
  };
  heard: (text: string) => void = (text: string) => {
  };
  /** list 是已经按小窗宽度切好的短句，页面直接往小窗里推就行。 */
  reply: (show: string, speak: string, list: string[]) => void =
    (show: string, speak: string, list: string[]) => {
    };
  /**
   * 后端额外给的两样东西：老人可以说的话（胶囊）、已经替他做了的事（红条）。
   * 单独开一个回调，是因为它们可能为空，而且不一定每句都有。
   */
  extras: (opts: string[], acts: string[]) => void =
    (opts: string[], acts: string[]) => {
    };
  /** 通话结束。why 是要给老人看的一句话。 */
  ended: (why: string) => void = (why: string) => {
  };
  /**
   * 小窗信号（2026-12-05）：`ask` 这一轮在问要不要开、`yes` 答应了该开、`no` 不用。
   * 单独一条回调，是因为它要触发的不是「说话」而是「开窗」——
   * 开窗是页面和系统的事，Call 这一层不碰 PiP。
   */
  pip: (sig: string) => void = (sig: string) => {
  };
  /**
   * 过渡提示，只换小窗底部那行字，不动状态机。
   * 传空串＝恢复默认那句（我在听／我想一下）。
   * 存在的原因：状态机只有听/想/说三态，而「说完话到屏幕出字」这一段
   * 有 1.8–3 秒的纯等待。这段里状态还是「听」，但老人在等的其实是「转文字」。
   */
  stage: (text: string) => void = (text: string) => {
  };
  /** 说话的音量 0~100，给小窗底部那条会弯的线用。 */
  level: (v: number) => void = (v: number) => {
  };
}

/**
 * 挂断词。分两档，是为了避免「把正常问句当成挂断」。
 *
 * 强词：不陪了 / 不聊了 / 挂了吧 / 拜拜 / 先这样 / 结束吧 / 关了吧 / 退出去
 *   出现在句首就算，或者整句不超过 8 个字时出现在任何位置都算 ——
 *   「好了不陪了」「不陪了我要做饭去」都能挂上。
 * 弱词：不说了 / 别说了 / 再见 / 停吧
 *   只在整句不超过 4 个字时算。因为「这个东西怎么不说了」「再见一面怎么约」
 *   都是正常问句，一旦误判，老人会以为按坏了。
 *
 * 「不用了」「好了」「行」一个都不收 —— 这三个在正常问答里天天出现
 * （「要不要加个蛋」「不用了」），收进来会把好好的话说断。
 */
const BYE_HEAD: string[] = [
  '不陪了', '不聊了', '挂了吧', '拜拜', '先这样', '结束吧', '关了吧'
];
/** 不做句首匹配：「退出去这个页面怎么弄」是问怎么关，不是要挂。 */
const BYE_MID: string[] = ['退出去'];
const BYE_SOFT: string[] = ['不说了', '别说了', '再见', '停吧'];

function strip(raw: string): string {
  return (raw === undefined || raw === null) ? '' : raw.replace(/[\s，。！？、,.!?；;…~～]/g, '');
}

export function isBye(raw: string): boolean {
  const t: string = strip(raw);
  if (t.length === 0 || t.length > 12) {
    return false;
  }
  if (t.length <= 4) {
    for (let i = 0; i < BYE_SOFT.length; i++) {
      if (t.indexOf(BYE_SOFT[i]) >= 0) {
        return true;
      }
    }
  }
  for (let i = 0; i < BYE_HEAD.length; i++) {
    if (t.indexOf(BYE_HEAD[i]) === 0) {
      return true;
    }
  }
  if (t.length <= 8) {
    for (let i = 0; i < BYE_HEAD.length; i++) {
      if (t.indexOf(BYE_HEAD[i]) >= 0) {
        return true;
      }
    }
    for (let i = 0; i < BYE_MID.length; i++) {
      if (t.indexOf(BYE_MID[i]) >= 0) {
        return true;
      }
    }
  }
  return false;
}

export class Call {
  /**
   * 会听的那只耳朵。普通话用端侧 Asr（快、离线），
   * 方言用 CloudAsr（慢 1–2 秒，但四川话/粤语/上海话真能认）。
   * 两者接口一样，下面的循环代码不用改。
   */
  private ear: Ear = new Asr();
  private tts: Tts = new Tts();
  /**
   * 会话 id。**不能每次 new 一个** —— 老人给角色起的名字、自己的称呼
   * 都挂在这个会话上。原来写的是 'c' + Date.now()，挂断再进通话页就换新会话，
   * 「以后叫你豆豆」白说了。现在从 preferences 里取，首次生成、以后一直用。
   * 存储不可用时才退回临时 id：宁可这次记不住，也得先能通话。
   */
  private sid: string = '';
  private alive: boolean = false;
  private state: CallState = CallState.Idle;
  /**
   * 正在插话（点「小窗」自报家门、点「再讲」重念）。
   * 插话期间必须闭麦：喇叭在响，麦克风一开就会录到自己说的话，
   * 再发回后端 —— 小智开始跟自己聊天。这不是 bug，是物理。
   */
  private asideing: boolean = false;

  hooks: CallHooks = new CallHooks();

  /** 取会话 id：先问持久化，取不到才现生成。见字段 sid 上的注释。 */
  private mySid(): string {
    if (this.sid.length > 0) {
      return this.sid;
    }
    const saved: string = History.sid();
    this.sid = saved.length > 0 ? saved : ('c' + Date.now());
    return this.sid;
  }

  isOn(): boolean {
    return this.alive;
  }

  stateNow(): CallState {
    return this.state;
  }

  /**
   * 开始通话。返回空串表示已经跑起来了；返回非空是给老人看的原因。
   * greet：开场那句话，比如「我在这儿，您慢慢弄，卡住就喊我」。传空串就不说。
   * dialect：mandarin 用端侧引擎；sichuan / cantonese / shanghai 走云端 SIS。
   */
  async begin(greet: string, dialect: string = 'mandarin'): Promise<string> {
    if (this.alive) {
      return '';
    }
    const d: string = (dialect === undefined || dialect === null || dialect.length === 0)
      ? 'mandarin' : dialect;
    // 换引擎必须在开始之前：中途换会让正在录的那一段丢掉。
    // 2026-11-22 起默认 d='auto'：端侧引擎只认普通话、还拿不到录音，
    // 认不出方言也没法"重听"，所以自动识别只能走云端。
    // mandarin 这个分支留着，给以后设置里手动选「极速普通话」用。
    this.ear = (d === 'mandarin') ? new Asr() : new CloudAsr(d);

    /* 把这只耳朵的进度接到小窗上：
       ① 中间结果还在冒 → 底部那条线弯着跳，老人一看就知道「它在听我」；
       ② 开始收尾识别 → 底部换成「正在转为文字」，别让他对着死屏幕猜。 */
    this.ear.onStage = (text: string) => {
      this.hooks.stage(text);
    };
    this.ear.onLevel = (v: number) => {
      this.hooks.level(v);
    };

    const e0: string = await this.ear.ready();
    if (e0.length > 0) {
      return e0;
    }

    // 先置位再问候：这样问候期间老人按「不陪了」，end() 能立刻生效，
    // 不会出现「说了挂断、它还在自说自话」。
    this.alive = true;

    // 开场先说话：小智先出声，老人才知道「按下去了、它在」。
    // 这一步也顺便把 TTS 引擎预热掉，第一句真实答复不会卡在起手上。
    const g: string = (greet === undefined || greet === null) ? '' : greet.trim();
    if (g.length > 0) {
      this.setState(CallState.Speaking);
      this.hooks.reply(g, g, pieces(g));
      await this.tts.speak(g);
      if (!this.alive) {
        return '';
      }
      await sleep(500);
    }

    this.loop();
    return '';
  }

  /** 挂断。幂等，重复调没事。 */
  async end(): Promise<void> {
    if (!this.alive) {
      this.setState(CallState.Idle);
      return;
    }
    this.alive = false;
    this.tts.stop();
    this.setState(CallState.Idle);
  }

  /** 「我在说，您听」时按一下屏幕 → 停掉这一句，立刻回到听。 */
  hush(): void {
    this.tts.stop();
  }

  /**
   * 插一句。不打断通话，只是抢在下一轮听之前把这句话说完。
   *
   * 两个用途：
   *   · 点「小窗」缩下去时，先说自己是干什么的、举一个缴费的例子；
   *   · 点「再讲」时，把上一句原话重念一遍（老人最常说的就是「你再说一遍」）。
   *
   * 做法是先把耳朵掐了再念：正在 listenOnce 的那一句作废，念完重新开始听。
   * 不掐的话，喇叭的声音会被麦克风录进去，识别成文字发回后端，
   * 小智就开始回答自己刚说的话。真机上会看到它自问自答，很吓人。
   */
  async aside(text: string): Promise<void> {
    const t: string = (text === undefined || text === null) ? '' : text.trim();
    if (!this.alive || this.asideing || t.length === 0) {
      return;
    }
    this.asideing = true;
    this.ear.abort();
    // 走同一条 reply 通路：主页面显示这句话，小窗跟着推气泡，节奏一致
    this.hooks.reply(t, t, pieces(t));
    this.setState(CallState.Speaking);
    await this.tts.speak(t);
    this.asideing = false;
    if (this.alive) {
      this.setState(CallState.Listening);
    }
  }

  private setState(s: CallState): void {
    if (this.state === s) {
      return;
    }
    this.state = s;
    this.hooks.state(s, hintOf(s));
  }

  /**
   * 主循环。整个通话期间只跑这一份，退出靠 alive=false。
   */
  private async loop(): Promise<void> {
    let empty: number = 0;
    let fail: number = 0;

    while (this.alive) {
      // 插话还没说完就别开麦 —— 一开就录到自己念的字
      if (this.asideing) {
        await sleep(150);
        continue;
      }
      // 新一轮开始，先把上一轮那句「正在转为文字」撤掉，再切回「我在听」
      this.hooks.stage('');
      this.setState(CallState.Listening);
      const h: Heard = await this.ear.listenOnce(15000);
      if (!this.alive) {
        return;
      }
      // 这一句是被 aside 掐断的，内容作废，直接重新听
      if (this.asideing) {
        continue;
      }

      // ① 引擎报错：多半是一句话没人声、或麦克风被别的应用抢了。
      //    不退出通话 —— 老人以为按一下就坏了，比听不见更糟。
      if (h.err.length > 0) {
        fail += 1;
        if (fail >= 2) {
          fail = 0;
          this.hooks.state(CallState.Listening, h.err);
          await sleep(1200);
        }
        continue;
      }
      fail = 0;

      // ② 一个人没出声：累计三次就自己挂，别让他以为还连着却一直没反应。
      const t: string = h.text.trim();
      if (t.length === 0) {
        empty += 1;
        if (empty === 2) {
          this.hooks.state(CallState.Listening, '没听清，您大点声');
        }
        if (empty >= 3) {
          this.alive = false;
          this.setState(CallState.Idle);
          this.hooks.ended('一会儿没听见您说话，我先歇着。要用就再点一下');
          return;
        }
        continue;
      }
      empty = 0;

      // ③ 语音挂断。老人不爱找按钮，直接说「好了不陪了」最自然。
      if (isBye(t)) {
        this.alive = false;
        this.setState(CallState.Idle);
        this.hooks.ended('好，我先不打扰您');
        return;
      }

      this.hooks.heard(t);
      await this.sayTurn(t);
      if (!this.alive) {
        return;
      }

      // ④ 尾巴缓冲。扬声器有余响，立刻开麦会把最后半个字录进去。
      await sleep(700);
    }
  }

  /**
   * 拿一句话去问后端，把答复推出去、念出来。
   * 主循环和「点胶囊」共用这一份 —— 两条路必须完全一样，
   * 否则老人点了胶囊会听到另一个音色、看到另一套句子。
   */
  private async sayTurn(t: string): Promise<void> {
    this.setState(CallState.Thinking);
    const turn: Turn = await Api.chat(t, this.mySid());
    if (!this.alive) {
      return;
    }

    const show: string = turn.show;
    const speak: string = (turn.speak === undefined || turn.speak.length === 0) ? show : turn.speak;
    this.hooks.reply(show, speak, pieces(show));
    this.hooks.extras(turn.options, turn.actions);
    // 小窗信号跟着这一句一起送出去。放在 reply 之后：
    // 先把老人要读的字放上去，再去开窗 —— 开窗要等系统那边回调，
    // 先开窗后出字的话，他先看见一个不认识的小方块，字还没出来。
    this.hooks.pip(turn.pip);

    this.setState(CallState.Speaking);
    await this.tts.speak(speak);
  }

  /**
   * 老人点胶囊 = 他说了这句话。麦克风先掐掉再问 ——
   * 不掐的话，小智念答复的时候麦还开着，会把自己的话录进去再发一次。
   */
  async askText(t: string): Promise<void> {
    const q: string = (t === undefined || t === null) ? '' : t.trim();
    if (!this.alive || this.asideing || q.length === 0) {
      return;
    }
    this.asideing = true;
    this.ear.abort();
    this.hooks.heard(q);
    await this.sayTurn(q);
    this.asideing = false;
    if (this.alive) {
      this.setState(CallState.Listening);
    }
  }
}
