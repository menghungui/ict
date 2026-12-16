/**
 * 画中画里那层"气泡流 + 大头 + 底部一条会弯的线"。
 *
 * 平台事实（2026-11 核对官方文档）：
 *   PiP 的内容区只能放视频 Surface，但 PiPConfiguration 支持 customUIController，
 *   往上面盖一层任意 ArkUI 组件。官方对那一层的限制原文是：
 *   「自定义显示的 UI 无法响应交互事件，仅用于展示（如标题、水印等）」
 *   —— 所以这一层永远点不了，交互只能走语音。这正是我们要的。
 *
 * 布局约定（19 日定稿）：
 *   最底下是小智大头 + 状态字，其上是气泡；越新越靠下，旧的被顶上去，快出顶时淡化。
 *   窗口比例 1000:640，底部一行占 54vp，最底再留 14vp 给那条线，其余全给气泡。
 *
 * 2026-11-20 三处改动：
 *   ① 大头从「黄圆 + 智字」的占位换成真实形象（rawfile/xiaozhi.svg）。
 *   ② 底色从半透明黑换成半透明米黄 —— 我们要的是「一张纸浮在微信上面」。
 *   ③ 底部加一行状态：我在听 / 我想一下 / 我在说。
 *
 * 2026-11-21 两处改动（真机反馈）：
 *   ④ 底部加一条横线，人一说话就上下弯着跳。原来只有一个静止的圆点 + 一行字，
 *      老人不确定「它到底有没有在听我」，会反复对着屏幕喊。
 *      这条线不靠 ArkUI 的动画做（customUI 是 BuilderNode，没有 @State 可驱动），
 *      而是由 BubbleNodeController 每 80 毫秒推一次新参数重画 —— 幅度由音量决定，
 *      人停下不说话就不推了，线自己回落成直线，不空转。
 *   ⑤ 状态字可以被外部改写（hint）。端侧说完话有 1.8 秒 vadEnd、云端还要上传识别，
 *      这段里状态机仍然是「听」，但老人在等的是「转文字」，就必须说「正在转为文字」。
 *      只换字、不动状态机 —— 状态机一动，页面上的按钮和气泡逻辑全跟着动，不值得。
 */
import { BuilderNode, FrameNode, NodeController, UIContext } from '@kit.ArkUI';

/** 小窗里同时最多露几条。多了老人看不清，也没必要。 */
export const MAX_SHOW: number = 5;

const FS: number = 12;   // 气泡字号。小窗就这么大，再大一条塞不下几个字。
const LH: number = 16;

/** 底部状态：和小智现在干什么一一对应，和 Call 的 CallState 同值。 */
export const MODE_IDLE: number = 0;
export const MODE_LISTEN: number = 1;
export const MODE_THINK: number = 2;
export const MODE_SPEAK: number = 3;

/** 那条线的段数。18 段铺满小窗宽度，每段不到 6vp，接起来就是一条线。 */
const WAVE_N: number = 18;
/** 最大上下摆幅（vp）。再大就顶到状态字上了。 */
const WAVE_AMP: number = 4.5;
/** 每次重画的相位步进。0.85 配 80ms 一轮，大约两秒走完一个完整波形。 */
const WAVE_STEP: number = 0.85;
/** 重画间隔。80ms≈12.5 帧，小窗里够顺；再快对低端机是白烧电。 */
const TICK_MS: number = 80;

let SEQ: number = 0;

function makeIdx(n: number): number[] {
  const a: number[] = [];
  for (let i = 0; i < n; i++) {
    a.push(i);
  }
  return a;
}

const WAVE_IDX: number[] = makeIdx(WAVE_N);

export class Bubble {
  id: string;
  text: string;
  mine: boolean;

  constructor(text: string, mine: boolean) {
    SEQ += 1;
    this.id = 'b' + SEQ;
    this.text = text;
    this.mine = mine;
  }
}

export class BubbleParams {
  list: Bubble[];
  mode: number;
  /** 改写状态字。空串＝按 mode 说默认那句。 */
  hint: string;
  /** 那条线此刻的幅度 0~1。0 就是一条直线。 */
  amp: number;
  /** 波形相位，每帧往前走一点。 */
  phase: number;

  constructor(list: Bubble[], mode: number, hint: string, amp: number, phase: number) {
    this.list = list;
    this.mode = mode;
    this.hint = hint;
    this.amp = amp;
    this.phase = phase;
  }
}

/** 越靠上越淡，做出"要被挤出去"的感觉。 */
function bubbleOpacity(idx: number, total: number): number {
  if (total < MAX_SHOW) {
    return 1;
  }
  if (idx === 0) {
    return 0.26;
  }
  if (idx === 1) {
    return 0.60;
  }
  return 1;
}

function modeText(mode: number, hint: string): string {
  if (hint.length > 0) {
    return hint;
  }
  if (mode === MODE_LISTEN) {
    return '我在听';
  }
  if (mode === MODE_THINK) {
    return '我想一下';
  }
  if (mode === MODE_SPEAK) {
    return '我在说';
  }
  return '小智';
}

function modeColor(mode: number, hint: string): string {
  if (hint.length > 0) {
    return '#8A7A4A';   // 土黄＝在处理，和「我想一下」同一档
  }
  if (mode === MODE_LISTEN) {
    return '#3A6B52';   // 墨绿＝听着
  }
  if (mode === MODE_SPEAK) {
    return '#C15B33';   // 暖橘＝说着
  }
  if (mode === MODE_THINK) {
    return '#8A7A4A';
  }
  return '#4A4A44';
}

/**
 * 第 i 段此刻该偏离中线多少。
 * 两端钉住、中间放开（sin(πi/(N-1)) 那个包络），看起来像一根被拨动的弦，
 * 而不是一排柱子整体上下平移 —— 后者像进度条，不像人在说话。
 */
function waveY(i: number, amp: number, phase: number): number {
  if (amp <= 0) {
    return 0;
  }
  const env: number = Math.sin(Math.PI * i / (WAVE_N - 1));
  return Math.sin(phase + i * 0.62) * WAVE_AMP * amp * env;
}

@Builder
export function pipRoot(params: BubbleParams) {
  Column() {
    // 上半：气泡区。内容从底部往上堆，溢出部分被裁掉。
    Column({ space: 4 }) {
      ForEach(params.list, (item: Bubble, idx: number) => {
        Row() {
          Text(item.text)
            .fontSize(FS)
            .lineHeight(LH)
            .fontColor(item.mine ? '#4A3800' : '#1E1E1E')
            .backgroundColor(item.mine ? '#F3DCA8' : '#FFFDF6')
            .borderRadius(9)
            .border({ width: 1, color: item.mine ? '#D8BC7E' : '#DCD4BE' })
            .padding({ left: 7, right: 7, top: 4, bottom: 4 })
            .maxLines(2)
            .textOverflow({ overflow: TextOverflow.Ellipsis })
            .constraintSize({ maxWidth: '96%' })
            .opacity(bubbleOpacity(idx, params.list.length))
        }
        .width('100%')
        .justifyContent(item.mine ? FlexAlign.End : FlexAlign.Start)
      }, (item: Bubble) => item.id)
    }
    .layoutWeight(1)
    .width('100%')
    .justifyContent(FlexAlign.End)
    .alignItems(HorizontalAlign.Center)
    .padding({ left: 6, right: 6, top: 8 })
    .clip(true)

    // 下半：大头 + 状态。状态字是老人判断「能不能说话」的唯一线索。
    Row({ space: 6 }) {
      Image($rawfile('xiaozhi.svg'))
        .width(38)
        .height(38)
        .draggable(false)

      Row({ space: 5 }) {
        Row()
          .width(7)
          .height(7)
          .borderRadius(4)
          .backgroundColor(modeColor(params.mode, params.hint))
        Text(modeText(params.mode, params.hint))
          .fontSize(11)
          .fontColor(modeColor(params.mode, params.hint))
          .fontWeight(params.mode === MODE_IDLE && params.hint.length === 0
            ? FontWeight.Normal : FontWeight.Medium)
          .maxLines(1)
      }
      .alignItems(VerticalAlign.Center)
    }
    .width('100%')
    .height(52)
    .padding({ left: 6, right: 6 })
    .justifyContent(FlexAlign.Start)

    /* 最底那条线。
       安静时是一根 3vp 高的直棍；人一开口就一段一段错开上下跳，
       幅度跟着音量走，说完自动回平。老人不用看字也知道「它在听我」。
       每段用 layoutWeight 平分宽度 —— customUI 里拿不到确切像素宽，
       算死数字会在不同尺寸的小窗上露出缝。 */
    Row() {
      ForEach(WAVE_IDX, (i: number) => {
        Row()
          .layoutWeight(1)
          .height(3)
          .borderRadius(2)
          .backgroundColor(modeColor(params.mode, params.hint))
          .opacity(params.amp > 0 ? 0.9 : 0.28)
          .offset({ y: waveY(i, params.amp, params.phase) })
          .margin({ left: 0.8, right: 0.8 })
      }, (i: number) => 'w' + i)
    }
    .width('100%')
    .height(14)
    .padding({ left: 9, right: 9, bottom: 3 })
    .alignItems(VerticalAlign.Center)
  }
  .width('100%')
  .height('100%')
  .backgroundColor('#E6F7F1E2')
  .borderRadius(12)
  .border({ width: 1, color: '#C9C0A8' })
}

/**
 * 交给 PiP 的 customUIController。
 * PiP 内部会调 makeNode 拿节点；之后我们调 setList / setMode / setHint / setLevel 推新内容。
 */
export class BubbleNodeController extends NodeController {
  private node: BuilderNode<[BubbleParams]> | null = null;
  private list: Bubble[] = [];
  private mode: number = MODE_IDLE;
  private hint: string = '';
  private amp: number = 0;
  private phase: number = 0;
  /** 最近一次听到的音量 0~100。没人再报就自己衰减，不需要「说完了」这个信号。 */
  private lvl: number = 0;
  private timer: number = -1;

  makeNode(ctx: UIContext): FrameNode | null {
    if (this.node === null) {
      const n: BuilderNode<[BubbleParams]> = new BuilderNode<[BubbleParams]>(ctx);
      n.build(wrapBuilder<[BubbleParams]>(pipRoot),
        new BubbleParams(this.list, this.mode, this.hint, this.amp, this.phase));
      this.node = n;
    }
    return this.node.getFrameNode();
  }

  setList(list: Bubble[]): void {
    this.list = list.slice();
    this.flush();
  }

  setMode(mode: number): void {
    if (this.mode === mode) {
      return;
    }
    this.mode = mode;
    if (mode === MODE_IDLE) {
      this.stopTicking();
    } else {
      this.startTicking();
    }
    this.flush();
  }

  /** 换状态字。空串＝恢复默认（我在听／我想一下）。 */
  setHint(hint: string): void {
    const h: string = (hint === undefined || hint === null) ? '' : hint;
    if (this.hint === h) {
      return;
    }
    this.hint = h;
    this.flush();
  }

  /** 外部报音量 0~100。只报「人在说」，不报「说完了」——衰减由 tick 负责。 */
  setLevel(v: number): void {
    if (v <= 0) {
      return;
    }
    this.lvl = v > 100 ? 100 : v;
    this.startTicking();
  }

  count(): number {
    return this.list.length;
  }

  /** 线要动起来才开定时器；一条平线不需要每 80 毫秒重画一次。 */
  startTicking(): void {
    if (this.timer !== -1) {
      return;
    }
    this.timer = setInterval(() => {
      this.tick();
    }, TICK_MS);
  }

  stopTicking(): void {
    if (this.timer !== -1) {
      clearInterval(this.timer);
      this.timer = -1;
    }
    this.lvl = 0;
    if (this.amp !== 0) {
      this.amp = 0;
      this.flush();
    }
  }

  private tick(): void {
    const before: number = this.amp;
    this.lvl = this.lvl * 0.82;                 // 没人再报，1 秒内落回 0
    const target: number = this.lvl / 100;
    const next: number = this.amp * 0.55 + target * 0.45;   // 平滑，别一跳一跳
    this.amp = (next < 0.02) ? 0 : next;
    if (before === 0 && this.amp === 0) {
      // 一直安静，也一直没在动：什么都不用推。定时器保留着，
      // 下一次 setLevel 会立刻再弯起来。
      return;
    }
    this.phase += WAVE_STEP;
    this.flush();
  }

  private flush(): void {
    if (this.node !== null) {
      this.node.update(new BubbleParams(this.list, this.mode, this.hint, this.amp, this.phase));
    }
  }
}
