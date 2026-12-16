/**
 * 桌面卡片 · 后台能力（2026-12-07）
 *
 * 做什么：老人把卡片放到桌面，不解锁、不开 App 就能看见小智在不在，
 * 点一下直接进来说话。这是适老化里最省事的一个入口 ——
 * 原来的路是「找到图标 → 点开 → 再点那颗大按钮」，三步变一步。
 *
 * 为什么由它来刷新，而不是让 App 自己刷：
 * 卡片刷新是系统级定时（form_config 里配的每 30 分钟一次 + 每天定点），
 * 系统会把 FormExtensionAbility 拉起来跑一下再收回去。这比 BgTask
 * 常驻省电得多，也不容易被系统清掉。
 *
 * 为什么卡片内容只有问候语、不带真实数据：
 * 卡片里能放的只有一段短文本，放了天气、步数那种东西，老人会当成
 * 「它还在管别的事」。卡片只说一句「我在」，其余进门再说。
 *
 * 三个钩子：
 *   onAddForm    他刚把卡片拖到桌面 → 立刻给一句问候
 *   onUpdateForm 到点了系统叫我们刷 → 按当前钟点换问候
 *   onRemoveForm 他把卡片删了 → 什么都不用做（没有要清的状态）
 */
import { formBindingData, FormExtensionAbility, formProvider } from '@kit.FormKit';
import { Want } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { hilog } from '@kit.PerformanceAnalysisKit';

const DOMAIN: number = 0x0001;
const TAG: string = 'ylzs';

/**
 * 按钟点挑一句问候。
 *
 * 为什么不用「早安/晚安」这种固定说法：卡片是定时刷的，如果文案不跟钟点走，
 * 老人下午四点打开桌面，卡片上还写着「早上好」—— 他一看就知道这是块死板子，
 * 以后就不看它了。（同族缺陷 D-47：排的时刻和实际时刻要跟着实际走。）
 *
 * 每句都控制在 6 个字以内：2x2 的格子就这么大，字大了要折成三行。
 */
function greetNow(): string {
  const h: number = new Date().getHours();
  if (h >= 5 && h < 8) {
    return '早，吃了没';
  }
  if (h >= 8 && h < 11) {
    return '我在这儿呢';
  }
  if (h >= 11 && h < 13) {
    return '到饭点了';
  }
  if (h >= 13 && h < 18) {
    return '坐会儿，说说话';
  }
  if (h >= 18 && h < 22) {
    return '天黑了，我在';
  }
  return '睡不着？我陪您';
}

/** 卡片要显示的数据。键名必须和 Card.ets 里的 @LocalStorageProp 完全一致，
 *  写错一个字母不会报错，只是那块永远是默认值（同族：靠名字引用的东西）。
 *
 *  用 Record<string, string> 而不是自定义 interface：formBindingData
 *  要的是能直接序列化成卡片的键值对，Record 就是它要的形状；
 *  interface 实例在这条路上要多绕一层，没必要。 */
function buildData(): Record<string, string> {
  const d: Record<string, string> = {
    'greet': greetNow(),
    'hint': '点我说话'
  };
  return d;
}

export default class EntryFormAbility extends FormExtensionAbility {
  onAddForm(want: Want): formBindingData.FormBindingData {
    hilog.info(DOMAIN, TAG, 'form onAddForm');
    const d: Record<string, string> = buildData();
    return formBindingData.createFormBindingData(d);
  }

  onUpdateForm(formId: string): void {
    const d: Record<string, string> = buildData();
    try {
      formProvider.updateForm(formId, formBindingData.createFormBindingData(d))
        .catch((err: BusinessError) => {
          // 刷不上就保持上一句。不许把卡片刷成空白 —— 空白卡片老人会以为坏了。
          hilog.warn(DOMAIN, TAG, 'form update failed: %{public}s', JSON.stringify(err));
        });
    } catch (err) {
      hilog.warn(DOMAIN, TAG, 'form update throw');
    }
  }

  onRemoveForm(formId: string): void {
    hilog.info(DOMAIN, TAG, 'form onRemoveForm');
  }
}
