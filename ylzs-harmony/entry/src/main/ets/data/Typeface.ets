/**
 * 字号三档（2026-12-07）
 *
 * 为什么要有：H5 那边早就有五档（`data-fs`），原生端一个都没有 ——
 * 首页 40 多处 fontSize 全是写死的数字（36 / 30 / 26 / 23 / 17 …）。
 * 老人在 App 里调不了字，会觉得「这个在小程序里能调，装上 App 反而不行」。
 *
 * 为什么只做三档、不做五档：
 *   ① 手机屏比 H5 的竖屏窄，1.3 倍往上就会把「点击开始说话」那颗键挤到屏外；
 *   ② 三档是老人能记住的上限 —— 让他从五档里挑，等于又给他出了一道题。
 *
 * 倍率是**乘上去**，不是换单位：0.85 倍做「小」没有意义，
 * 我们的问题从来不是字太大，而是他看不清。
 *
 * 上限 1.3 是量出来的（详见 docs 里的「一屏」记录）：1.3 倍时
 * 首页那屏仍放得下主按钮 + 一句方言说明。再大就要滚动，而老人不会滚。
 */
import { preferences } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';

const NAME: string = 'ylzs_typeface';
const KEY: string = 'level';

/** 倍率表。改这里必须同时改 NAMES，否则「点的是特大、看起来还是标准」。 */
const RATES: number[] = [1.0, 1.15, 1.3];
const NAMES: string[] = ['标准', '大', '特大'];
const DEFAULT_LEVEL: number = 1;   // 首次进来直接给「大」：默认就该偏大，不让老人自己找

export class Typeface {
  private static store: preferences.Preferences | undefined = undefined;

  static init(ctx: common.Context): void {
    if (Typeface.store !== undefined) {
      return;
    }
    try {
      const opt: preferences.Options = { name: NAME };
      Typeface.store = preferences.getPreferencesSync(ctx, opt);
    } catch (err) {
      // 存不了就用默认档，不影响用
    }
  }

  /** 0 标准 / 1 大 / 2 特大。越界一律回默认档，不许返回 undefined 让调用方去猜。 */
  static level(): number {
    const s = Typeface.store;
    if (s === undefined) {
      return DEFAULT_LEVEL;
    }
    try {
      const v = s.getSync(KEY, DEFAULT_LEVEL) as number;
      if (v === 0 || v === 1 || v === 2) {
        return v;
      }
      return DEFAULT_LEVEL;
    } catch (err) {
      return DEFAULT_LEVEL;
    }
  }

  static setLevel(i: number): void {
    const s = Typeface.store;
    if (s === undefined) {
      return;
    }
    try {
      s.putSync(KEY, i);
      s.flush();
    } catch (err) {
    }
  }

  /** 倍率。**必须**先过一遍下标校验：preferences 里存过旧值（比如 5）时，直接取会拿到 undefined。 */
  static rate(level: number): number {
    if (level < 0 || level >= RATES.length) {
      return RATES[DEFAULT_LEVEL];
    }
    return RATES[level];
  }

  /** 档位的中文名。**不能叫 name** —— ArkTS 里 static name 与内置的
   *  Function.name 冲突，编译直接报 10505001（2026-12-07 真踩过）。 */
  static label(level: number): string {
    if (level < 0 || level >= NAMES.length) {
      return NAMES[DEFAULT_LEVEL];
    }
    return NAMES[level];
  }

  static count(): number {
    return RATES.length;
  }
}
