/**
 * 首启同意（2026-12-07）
 *
 * 这个文件只做一件事：记住「他点过同意没有」。
 *
 * 为什么非要有：我方用了麦克风，还存他的身子情况（糖尿病）、家里人的情况
 * （闺女多久来一回）。华为应用市场对上架应用有硬要求 —— 敏感个人信息
 * 必须首次使用前单独告知并取得同意，拒绝后不得继续收集。
 * 之前端侧直接开机就要麦克风权限，一条告知都没有，审核会被打回。
 *
 * 为什么用 preferences 而不是模板那套 PersistenceV2（V2 状态）：
 * 本工程连 V1 都没铺开，为存一个布尔引入 V2 状态管理，等于为一行数据
 * 换一套渲染模型；而且 V2 在 API 12 上的可用性没人在这台机器上验过。
 * preferences 是 History.ets 已经在用的同一套，踩过的坑都踩过了。
 *
 * 存法：一个键，布尔。**同意过就不再问**；卸载重装才会再问一次。
 */
import { preferences } from '@kit.ArkData';
import { common } from '@kit.AbilityKit';

const NAME: string = 'ylzs_legal';
const KEY: string = 'agreed_v1';
const NO_KEY: string = 'refused_v1';

export class Consent {
  private static store: preferences.Preferences | undefined = undefined;

  static init(ctx: common.Context): void {
    if (Consent.store !== undefined) {
      return;
    }
    try {
      const opt: preferences.Options = { name: NAME };
      Consent.store = preferences.getPreferencesSync(ctx, opt);
    } catch (err) {
      // 存不了就退化成「每次都问」。宁可多问一次，也不能默认当作同意过 ——
      // 默认同意等于没征得同意，比不弹还糟。
    }
  }

  /** 取不到就当没同意。这条不许写反：把「读失败」当「同意过」是最危险的一种默认值。 */
  static agreed(): boolean {
    const s = Consent.store;
    if (s === undefined) {
      return false;
    }
    try {
      const v = s.getSync(KEY, false) as boolean;
      return v === true;
    } catch (err) {
      return false;
    }
  }

  static setAgreed(): void {
    const s = Consent.store;
    if (s === undefined) {
      return;
    }
    try {
      s.putSync(KEY, true);
      s.putSync(NO_KEY, false);
      s.flush();
    } catch (err) {
      // 写失败：这次会话里仍然按「刚同意过」走（调用方内存里那份为准），
      // 只是下次开还会问一遍。不影响他这一次用。
    }
  }

  /**
   * 他明确拒绝过。
   *
   * 记这个是为了**不再挡他**：拒绝过的人下次打开，直接看到首页，
   * 只在真去点「点击开始说话」时才把那段话弹出来。
   * 每次启动都拿一屏文字堵住他，他会以为这 App 坏了 —— 而审核要的
   * 只是「首次使用前告知」和「拒绝后不收集」，不是「每次都拦」。
   */
  static refused(): boolean {
    const s = Consent.store;
    if (s === undefined) {
      return false;
    }
    try {
      const v = s.getSync(NO_KEY, false) as boolean;
      return v === true;
    } catch (err) {
      return false;
    }
  }

  static setRefused(): void {
    const s = Consent.store;
    if (s === undefined) {
      return;
    }
    try {
      s.putSync(NO_KEY, true);
      s.flush();
    } catch (err) {
    }
  }
}
