/**
 * 聊天历史。存在 preferences 里，App 关掉再开还在。
 *
 * 为什么不用 JSON：答复里本来就有换行、引号、书名号，JSON 一来要转义，
 * 二来 ArkTS 的 JSON.parse 断言回对象数组很啰嗦。这里用两个控制字符分隔：
 *   \u0001 分字段（谁 / 说什么 / 什么时候）
 *   \u0002 分记录
 * 这俩字符在正常中文输入里不会出现，写之前还会被清掉一遍。
 *
 * 上限 300 条。老人一天说不了几句，300 条够翻一个月；再多就占内存了。
 */
import { preferences } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';

const NAME: string = 'ylzs_hist';
const KEY: string = 'lines';
const SID_KEY: string = 'sid';
const MAX: number = 300;
const F: string = '\u0001';
const R: string = '\u0002';

/** 一条记录。who：'me' 是老人说的，'ai' 是小智说的。 */
export class Line {
  who: string = '';
  text: string = '';
  ts: number = 0;

  constructor(who: string, text: string, ts: number) {
    this.who = who;
    this.text = text;
    this.ts = ts;
  }
}

export class History {
  private static store: preferences.Preferences | undefined = undefined;

  static init(ctx: common.UIAbilityContext): void {
    if (History.store !== undefined) {
      return;
    }
    try {
      const opt: preferences.Options = { name: NAME };
      History.store = preferences.getPreferencesSync(ctx, opt);
    } catch (err) {
      // 存不了就退化成「这次记住」，不让首页崩
    }
  }

  /** 按时间正序：最老的在前，最新的在后。 */
  static all(): Line[] {
    const s = History.store;
    const out: Line[] = [];
    if (s === undefined) {
      return out;
    }
    let raw: string = '';
    try {
      raw = s.getSync(KEY, '') as string;
    } catch (err) {
      return out;
    }
    if (raw.length === 0) {
      return out;
    }
    const rows: string[] = raw.split(R);
    for (let i = 0; i < rows.length; i++) {
      const p: string[] = rows[i].split(F);
      if (p.length >= 3) {
        const ts: number = parseInt(p[2], 10);
        out.push(new Line(p[0], p[1], isNaN(ts) ? 0 : ts));
      }
    }
    return out;
  }

  static add(who: string, text: string): void {
    const s = History.store;
    if (s === undefined) {
      return;
    }
    const t: string = (text === undefined || text === null)
      ? '' : text.replace(/[\u0001\u0002]/g, ' ').trim();
    if (t.length === 0) {
      return;
    }
    const cur: Line[] = History.all();
    cur.push(new Line(who, t, Date.now()));
    while (cur.length > MAX) {
      cur.shift();
    }
    const parts: string[] = [];
    for (let i = 0; i < cur.length; i++) {
      parts.push(cur[i].who + F + cur[i].text + F + cur[i].ts.toString());
    }
    try {
      s.putSync(KEY, parts.join(R));
      s.flush();
    } catch (err) {
      // 写失败不影响这次通话
    }
  }

  static clear(): void {
    const s = History.store;
    if (s === undefined) {
      return;
    }
    try {
      s.putSync(KEY, '');
      s.flush();
    } catch (err) {
    }
  }

  /**
   * 会话 id。**跨重启不变**，这一点是硬要求。
   *
   * 后端把老人给角色起的名字、老人自己的称呼都存在会话上下文里。
   * 原来 Call 里写的是 'c' + Date.now()，进一次通话页就新建一个会话 ——
   * 老人刚说完「以后叫你豆豆」，一挂断再进通话页，它又自称小包了。
   * 改名这件事全靠记性，记性一断就等于没改，老人会以为它没听明白。
   *
   * 首启用时间戳生成一次，之后一直用这一个。取不到（存储不可用）返回空串，
   * 调用方自己退回临时 id —— 宁可这次记不住，也不能让通话开不起来。
   */
  static sid(): string {
    const s = History.store;
    if (s === undefined) {
      return '';
    }
    try {
      let v: string = s.getSync(SID_KEY, '') as string;
      if (v.length > 0) {
        return v;
      }
      v = 'd' + Date.now() + Math.floor(Math.random() * 1000);
      s.putSync(SID_KEY, v);
      s.flush();
      return v;
    } catch (err) {
      return '';
    }
  }
}
