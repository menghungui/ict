/**
 * 桌面卡片 · 样子（2026-12-07）
 *
 * 2x2 一格，装三样东西：谁（小智）、一句问候、一句「点我说话」。
 *
 * 为什么只放这三样：
 *   ① 2x2 的格子就这么大。多塞一行，字号就得缩到 11，老人看不见；
 *   ② 卡片是「他在桌面上看见它还在」的东西，不是缩小的 App。
 *      放天气、步数、待办，等于告诉他「小智还管这些」，进了门他会问。
 *
 * 颜色和首页同一套（纸底、墨字、暖橘）。这一点不能凑合：
 * 桌面上的卡片和点开之后的首页必须是同一个东西，否则老人会以为点错了。
 *
 * 数据从 EntryFormAbility 通过 formBindingData 送进来，
 * 键名 `greet` / `hint` 两边必须一模一样 —— 写错不会报错，只是永远显示默认值。
 */
const C_BG: string = '#F6F1E2';
const C_INK: string = '#1E1E1E';
const C_INK2: string = '#4A4A44';
const C_BRAND: string = '#C15B33';

@Entry
@Component
struct Card {
  @LocalStorageProp('greet') greet: string = '我在这儿呢';
  @LocalStorageProp('hint') hint: string = '点我说话';

  build() {
    Column() {
      Row({ space: 6 }) {
        Circle()
          .width(8)
          .height(8)
          .fill(C_BRAND)
        Text('小智')
          .fontSize(13)
          .fontWeight(FontWeight.Bold)
          .fontColor(C_INK2)
        Blank()
      }
      .width('100%')

      Blank()

      Text(this.greet)
        .fontSize(18)
        .fontWeight(FontWeight.Bold)
        .fontColor(C_INK)
        .maxLines(2)
        .textOverflow({ overflow: TextOverflow.Ellipsis })
        .width('100%')

      Text(this.hint)
        .fontSize(13)
        .fontColor(C_BRAND)
        .fontWeight(FontWeight.Medium)
        .width('100%')
        .margin({ top: 2 })
    }
    .width('100%')
    .height('100%')
    .padding(12)
    .backgroundColor(C_BG)
    .borderRadius(16)
    .onClick(() => {
      /* 点整块卡片都算。**不**只让「点我说话」那行能点 ——
         老人的手指落点没那么准，他以为是点卡片，其实点在空白上，
         然后说「点了没反应」。 */
      postCardAction(this, {
        action: 'router',
        abilityName: 'EntryAbility',
        params: { 'from': 'card' }
      });
    })
  }
}
