/**
 * 端侧听与说。
 *
 * 用系统自带的 Core Speech Kit，不走云端 SIS —— 所以：
 *   · 不需要 AK/SK，不需要给华为云付费
 *   · 后端那个 501 的 /api/v2/asr 桩子可以一直不用管
 *   · 断网也能识别（online 改成 0 就是纯离线模型）
 *
 * 约束（官方）：识别语言只支持中文、英文；一次识别有静音自动结束，
 * 所以这里是「听一句 → 处理 → 再听一句」的轮次循环，不是常开会话。
 *
 * 2026-11-20 补两处，这两处决定了「像打电话」还是「像对讲机」：
 *
 *   ① vadEnd 从默认 800ms 拉到 1800ms。
 *      默认值下，老人说到一半换气超过 0.8 秒，识别就当他讲完了 ——
 *      「我想挂个…（停顿）…内科的号」会被切成两句，第一句直接被当成完整指令。
 *      1.8 秒是实测：正常换气 0.6–1.2 秒，真正说完了也就多等 1 秒。
 *
 *   ② 说完要等它真的念完，才能重新开麦。
 *      原来 speak() 是把话丢给引擎就返回，紧接着开麦 —— 麦克风立刻录到
 *      小智自己的声音，系统再识别成文字发回后端，就成了「自己跟自己说话」。
 *      现在 speak() 返回 Promise，按字数估时长，念完才 resolve。
 *      估时长而不是等引擎回调：Core Speech 的播报完成回调在各版本上字段不一致，
 *      估时最多白发呆一秒，不会编译不过。
 */
import { speechRecognizer, textToSpeech } from '@kit.CoreSpeechKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { util } from '@kit.ArkTS';
import { Api } from '../net/Api';
import { Recorder } from './Recorder';

function sleep(ms: number): Promise<void> {
  return new Promise<void>((done: () => void) => {
    setTimeout(done, ms);
  });
}

/** 建语音引擎最多等多久。正常几百毫秒，4 秒只兜异常（见 Asr.ready）。 */
const ENGINE_TIMEOUT_MS: number = 4000;

/**
 * 播报时长的两个界。语速 0.9 实测约 4 字/秒。
 *   上界（等不到回调就按它放行）：起手 1600ms + 每字 250ms
 *   下界（比这更早的「播完了」回调不信）：起手 400ms + 每字 112ms —— 语速 2.0 也快不过它
 */
const SLOW_BASE_MS: number = 1600;
const SLOW_MS_PER_CHAR: number = 250;
const FAST_BASE_MS: number = 400;
const FAST_MS_PER_CHAR: number = 112;

/** 一次听的结果。err 不为空表示这次没听成。 */
export class Heard {
  text: string = '';
  err: string = '';
}

export class Asr implements Ear {
  private engine: speechRecognizer.SpeechRecognitionEngine | undefined = undefined;
  /** 正在跑的那一次识别的 session。`abort()` 靠它把这次掐断。 */
  private curSid: string = '';

  /**
   * 过渡提示。老人说完话到屏幕出字之间有一段空白（端侧约 1.8 秒的 vadEnd，
   * 云端还要多一次上传+跑模型）。这段空白必须给一句话，否则他会以为卡死了。
   */
  onStage: (text: string) => void = (text: string) => {
  };

  /**
   * 「人正在说话」的信号 0~100。端侧引擎不开放音量，所以这里不是真实分贝，
   * 而是「中间结果又来了一个字」——有字就说明嘴还在动，小窗那条线就弯。
   * 停止上报后小窗自己衰减回直线，所以不需要 false 信号。
   */
  onLevel: (v: number) => void = (v: number) => {
  };

  /**
   * 引擎是重资源，整个 App 只建一次。返回空串表示就绪。
   *
   * 4 秒超时（2026-12-08 补，来自华为实践中心朗读助手案例）：
   * createEngine 是异步的，卡住时既不成功也不失败 —— 本来这里只有一个裸 await，
   * 那通话页就会永远停在「正在准备」，老人只看见转圈，按挂断才有反应。
   * 现在最多等 4 秒，超时按失败返回，Call 会把它变成一句能听懂的提示。
   * 正常设备建引擎是几百毫秒，4 秒只兜住异常。
   */
  async ready(): Promise<string> {
    if (this.engine !== undefined) {
      return '';
    }
    try {
      const p: speechRecognizer.CreateEngineParams = {
        language: 'zh-CN',
        online: 1,
        extraParams: { 'locate': 'CN', 'recognizerMode': 'short' }
      };
      const eng: speechRecognizer.SpeechRecognitionEngine = await Promise.race([
        speechRecognizer.createEngine(p),
        new Promise<speechRecognizer.SpeechRecognitionEngine>(
          (resolve: (v: speechRecognizer.SpeechRecognitionEngine) => void,
            reject: (e: Error) => void) => {
            setTimeout(() => {
              reject(new Error('timeout'));
            }, ENGINE_TIMEOUT_MS);
          })
      ]);
      this.engine = eng;
      return '';
    } catch (err) {
      const e = err as BusinessError;
      // 超时没有 code（Error 不是 BusinessError），单独给一句，别让老人看到「undefined」
      if (e === undefined || e.code === undefined) {
        return '语音准备太慢，您再说一次';
      }
      return '语音引擎打不开（' + e.code + '）';
    }
  }

  /**
   * 听一句。说完静音会自动结束，或者到 ms 毫秒强制结束。
   * 永远 resolve，不 reject —— 调用方只管看 err 字段。
   */
  listenOnce(ms: number = 15000): Promise<Heard> {
    const out: Heard = new Heard();
    const eng = this.engine;
    if (eng === undefined) {
      out.err = '语音引擎没准备好';
      return Promise.resolve(out);
    }
    const sid: string = 's' + Date.now();
    this.curSid = sid;
    let last: string = '';
    let done: boolean = false;
    /* 收尾计时器：中间结果停了 700 毫秒还没等到 onComplete，
       就认为「话说完了，正在把话变成字」。见下方 onResult。 */
    let quiet: number = -1;
    return new Promise<Heard>((resolve: (v: Heard) => void) => {
      const finish = (err: string): void => {
        if (done) {
          return;
        }
        done = true;
        if (this.curSid === sid) {
          this.curSid = '';
        }
        if (quiet !== -1) {
          clearTimeout(quiet);
          quiet = -1;
        }
        out.text = last;
        out.err = err;
        resolve(out);
      };
      const timer: number = setTimeout(() => {
        try {
          eng.finish(sid);
        } catch (err) {
          // 已经结束了就算了
        }
        finish('');
      }, ms);

      eng.setListener({
        onStart: (sessionId: string, message: string) => {
        },
        onEvent: (sessionId: string, code: number, message: string) => {
        },
        onResult: (sessionId: string, result: speechRecognizer.SpeechRecognitionResult) => {
          if (sessionId !== sid) {
            return;
          }
          // 中间结果会反复回调，取最后一次，不要拼接
          if (result.result !== undefined && result.result.length > 0) {
            last = result.result;
            // 还有字在冒 = 嘴还在动，小窗那条线就该弯
            this.onLevel(78);
            // 冒字停了 700 毫秒还没等到终稿，那就是在收尾识别了，先告诉老人一声
            if (quiet !== -1) {
              clearTimeout(quiet);
            }
            quiet = setTimeout(() => {
              quiet = -1;
              if (!done) {
                this.onStage('正在转为文字');
              }
            }, 700);
          }
        },
        onComplete: (sessionId: string, message: string) => {
          if (sessionId !== sid) {
            return;
          }
          clearTimeout(timer);
          finish('');
        },
        onError: (sessionId: string, code: number, message: string) => {
          if (sessionId !== sid) {
            return;
          }
          clearTimeout(timer);
          finish('没听清（' + code + '）');
        }
      });

      try {
        eng.startListening({
          sessionId: sid,
          audioInfo: {
            audioType: 'pcm',
            sampleRate: 16000,
            soundChannel: 1,
            sampleBit: 16
          },
          extraParams: {
            'recognitionMode': 0,
            'maxAudioDuration': 20000,
            // 见文件头 ①：1.8 秒才判断「说完了」
            'vadEnd': 1800
          }
        });
      } catch (err) {
        const e = err as BusinessError;
        clearTimeout(timer);
        finish('麦克风打不开（' + e.code + '）');
      }
    });
  }

  /**
   * 掐断正在听的这一句。finish() 会触发 onComplete，listenOnce 立刻 resolve，
   * 拿到的内容是按「空」处理的 —— 调用方（Call）知道这次不要。
   */
  abort(): void {
    const s: string = this.curSid;
    this.curSid = '';
    if (s.length === 0 || this.engine === undefined) {
      return;
    }
    try {
      this.engine.finish(s);
    } catch (err) {
      // 已经结束了就算了
    }
  }

  /** 页面销毁才调。中途别关，关了下次要重新建，老人会等好几秒。 */
  shutdown(): void {
    if (this.engine !== undefined) {
      try {
        this.engine.shutdown();
      } catch (err) {
        // 忽略
      }
      this.engine = undefined;
    }
  }
}

export class Tts {
  private engine: textToSpeech.TextToSpeechEngine | undefined = undefined;
  private seq: number = 0;
  private waiting: (() => void) | undefined = undefined;
  /** 正在念的那句的 requestId。结束回调靠它认出「这是不是我这一句」。 */
  private cur: string = '';
  /** 早于这个时刻的结束回调一律忽略，见 markDone。 */
  private trustAfter: number = 0;

  /**
   * 念一句，不等它念完。失败不抛、不阻断 —— 气泡已经出来了，念不出声不影响看字。
   * speed 0.9：老人听 1.0 略快，0.9 是实测比较舒服的档。
   */
  async say(text: string): Promise<void> {
    const t: string = (text === undefined || text === null) ? '' : text.trim();
    if (t.length === 0) {
      return;
    }
    try {
      if (this.engine === undefined) {
        const p: textToSpeech.CreateEngineParams = {
          language: 'zh-CN',
          person: 0,
          online: 1,
          extraParams: { 'style': 'interaction-broadcast', 'locate': 'CN', 'name': 'ylzs' }
        };
        this.engine = await textToSpeech.createEngine(p);
        this.attach();
      }
      this.seq += 1;
      const rid: string = 'r' + this.seq;
      this.cur = rid;
      const params: textToSpeech.SpeakParams = {
        requestId: rid,
        extraParams: {
          'queueMode': 0,
          'speed': 0.9,
          'volume': 1.0,
          'pitch': 1.0,
          'languageContext': 'zh-CN',
          'audioType': 'pcm',
          'playType': 1
        }
      };
      this.engine.speak(t, params);
    } catch (err) {
      // 念不出声就算了
    }
  }

  /**
   * 挂播报回调（2026-12-08 加）。只挂一次，建完引擎立刻挂。
   *
   * 挂不上不影响出声：speak() 里那条估时计时器一直留着当兜底。
   * 之所以要 try —— 各系统版本上这个回调的字段不完全一致，
   * 早期版本上直接写不进也是遇到过的事。
   */
  private attach(): void {
    const eng: textToSpeech.TextToSpeechEngine | undefined = this.engine;
    if (eng === undefined) {
      return;
    }
    try {
      eng.setListener({
        onStart: (requestId: string, response: textToSpeech.StartResponse) => {
        },
        onComplete: (requestId: string, response: textToSpeech.CompleteResponse) => {
          this.markDone(requestId, response.type);
        },
        onStop: (requestId: string, response: textToSpeech.StopResponse) => {
        },
        onError: (requestId: string, errorCode: number, errorMessage: string) => {
        }
      });
    } catch (err) {
      // 挂不上就退回估时，不影响出声
    }
  }

  /**
   * 引擎说「这句完了」。三个条件全对才放行：
   *   ① type === 1 —— 0 是「合成完」，音频还在放；1 才是「播完」。
   *   ② requestId === cur —— 否则是上一句的迟到回调。
   *   ③ 已经过了 trustAfter —— 比最快语速还早的回调不可信，
   *      宁可等估时上限，也不能早开麦（早开麦＝把小智自己的声音录回去）。
   */
  private markDone(requestId: string, type: number): void {
    if (type !== 1 || requestId !== this.cur) {
      return;
    }
    if (Date.now() < this.trustAfter) {
      return;
    }
    const w = this.waiting;
    if (w === undefined) {
      return;
    }
    this.waiting = undefined;
    w();
  }

  /**
   * 念一句，念完才 resolve。通话循环必须用它，不能用 say()。
   *
   * 判「念完」有两条路，取先到的那条（2026-12-08 改）：
   *   · 主判据：引擎的 onComplete（type=1），念完立刻醒，能省 1–2 秒；
   *   · 兜底：按字数估的上界，回调不来就等它 —— 老版本挂不上回调时行为与改前一致。
   * 下界 trustAfter 只为防「回调不可信导致早开麦」，正常回调碰不到它。
   */
  speak(text: string): Promise<void> {
    const t: string = (text === undefined || text === null) ? '' : text.trim();
    if (t.length === 0) {
      return Promise.resolve();
    }
    if (this.waiting !== undefined) {
      // 上一句还没等到点，先把它放掉，避免两个计时器都去 resolve
      const w = this.waiting;
      this.waiting = undefined;
      w();
    }
    const upper: number = SLOW_BASE_MS + t.length * SLOW_MS_PER_CHAR;
    return new Promise<void>((done: () => void) => {
      let fired: boolean = false;
      const end = (): void => {
        if (fired) {
          return;
        }
        fired = true;
        this.waiting = undefined;
        done();
      };
      this.waiting = end;
      this.trustAfter = Date.now() + FAST_BASE_MS + t.length * FAST_MS_PER_CHAR;
      setTimeout(end, upper);
      this.say(t);
    });
  }

  /** 打断：立刻停播，并把还在等的 speak() 放行。 */
  stop(): void {
    // 先作废这句话：停播后引擎可能还会补一个回调，不能让下一句把它当成自己的
    this.cur = '';
    if (this.engine !== undefined) {
      try {
        this.engine.stop();
      } catch (err) {
        // 忽略
      }
    }
    if (this.waiting !== undefined) {
      const w = this.waiting;
      this.waiting = undefined;
      w();
    }
  }
}

/**
 * 「会听的那只耳朵」的接口。
 *
 * 为什么要有这个接口：普通话走端侧引擎（快、离线、实时出字），
 * 方言只能走云端 SIS（慢 1–2 秒，但四川话/粤语/上海话真的能认）。
 * 两条路的调用方式完全一样，Call.ets 不用知道用的是哪一只。
 */
export interface Ear {
  ready(): Promise<string>;
  listenOnce(ms?: number): Promise<Heard>;
  shutdown(): void;
  /**
   * 掐掉正在听的这一句，让它立刻返回（返回的内容按空处理）。
   * 只有一个用处：小智要插话的时候必须先把麦克风关了，
   * 否则喇叭里念出来的字会被自己录进去，再发回后端 —— 它开始跟自己聊天。
   */
  abort(): void;
  /** 过程提示给谁听：Call 把它转成 hooks.stage，小窗底部那行字跟着变。 */
  onStage: (text: string) => void;
  /** 0~100。只报「人在说话」，人停下就不再报，由小窗自己衰减。 */
  onLevel: (v: number) => void;
}

/** 说话的音量阈值。安静房间 50–200，正常说话 800–4000，700 卡在中间。 */
const VAD_RMS: number = 700;
/** 说完以后等多久算「这句结束了」。老人换气 0.6–1.2 秒，取 1.4 秒兜住。 */
const VAD_END_MS: number = 1400;
/** 开录以后最多等多久有人开口。超过就当这次没人说话。 */
const WAIT_START_MS: number = 6000;

/**
 * 云端识别（方言用）。录一整段 WAV → base64 → /api/v2/asr → 文字。
 *
 * 和端侧引擎的区别必须说清楚，它决定了体验：
 *   · 端侧是流式的，边听边出字，说完立刻有结果；
 *   · 云端是整段的，必须先录完、再上传、再等云跑模型，一来一回 1–2 秒。
 *     所以这条路只在「老人选了方言」时用，普通话仍然走端侧。
 *
 * 云端没有 VAD（不知道什么时候说完），所以自己算音量：
 * 先等开口 → 开口后静音 1.4 秒就收尾 → 最长不超过 ms。
 */
export class CloudAsr implements Ear {
  private dialect: string = 'mandarin';
  private rec: Recorder = new Recorder();
  private busy: boolean = false;
  /** 被 abort 了。循环里看到就立刻收麦，这段录音作废。 */
  private cut: boolean = false;

  onStage: (text: string) => void = (text: string) => {
  };
  onLevel: (v: number) => void = (v: number) => {
  };

  constructor(dialect: string) {
    this.dialect = (dialect === undefined || dialect === null || dialect.length === 0)
      ? 'mandarin' : dialect;
  }

  async ready(): Promise<string> {
    return await this.rec.open();
  }

  async listenOnce(ms: number = 15000): Promise<Heard> {
    const out: Heard = new Heard();
    if (this.busy) {
      out.err = '还在认上一句';
      return out;
    }
    this.busy = true;
    try {
      const e0: string = await this.rec.start();
      if (e0.length > 0) {
        out.err = e0;
        return out;
      }

      const t0: number = Date.now();
      let spoke: boolean = false;
      let quietAt: number = 0;
      let cutNow: boolean = false;
      // 兜底：任何情况下 15 秒都要收，否则老人一直不说话，麦克风就一直开着
      while (true) {
        await sleep(200);
        // 小智要插话，先放手 —— 见 Call.aside()
        if (this.cut) {
          this.cut = false;
          cutNow = true;
          break;
        }
        const el: number = Date.now() - t0;
        const lv: number = this.rec.level();
        // 真实音量，200 毫秒一次：小窗底部那条线就是靠它弯的
        if (lv > 0) {
          const k: number = lv / 40;
          this.onLevel(k > 100 ? 100 : k);
        }
        if (!spoke) {
          if (lv >= VAD_RMS) {
            spoke = true;
            quietAt = 0;
          } else if (el >= WAIT_START_MS) {
            break;
          }
        } else {
          if (lv >= VAD_RMS) {
            quietAt = 0;
          } else if (quietAt === 0) {
            quietAt = Date.now();
          } else if (Date.now() - quietAt >= VAD_END_MS) {
            break;
          }
        }
        if (el >= ms) {
          break;
        }
      }

      const wav: Uint8Array = await this.rec.stop();
      // 44 是 WAV 头，只有头没有数据就是真的没说话；被掐断的那段也一律作废
      if (cutNow || wav.length <= 44) {
        out.text = '';
        out.err = '';
        return out;
      }

      /* 从这里开始是纯等待：上传 + 云端跑模型，1–2 秒屏幕上一动不动。
         必须先把这句话喊出来，否则老人以为按坏了，会一直重复说话。 */
      this.onStage('正在转为文字');

      const b64: string = new util.Base64Helper().encodeToStringSync(wav);
      const turn = await Api.asr(b64, this.dialect);
      if (turn.ok) {
        out.text = turn.show;
      } else {
        out.err = turn.show;
      }
      return out;
    } catch (err) {
      const e = err as BusinessError;
      out.err = '没听清（' + e.code + '）';
      return out;
    } finally {
      this.busy = false;
    }
  }

  abort(): void {
    this.cut = true;
  }

  shutdown(): void {
    this.rec.close();
  }
}

export { sleep };
