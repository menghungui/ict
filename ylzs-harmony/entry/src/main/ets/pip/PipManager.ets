/**
 * 画中画控制器。单例，负责：
 *   1. 造一个游离的 XComponent 节点（PiP 必须绑视频面，哪怕什么都不播）
 *   2. 把 BubbleNodeController 挂成 customUIController
 *   3. 对外只暴露 say() / clear() / stop()，页面不碰 PiP 细节
 *
 * 为什么要有 XComponent 却什么都不播：
 *   PiPConfiguration 必须带 componentController。我们不让它播视频，
 *   这层是黑的，反正会被 customUI 整个盖住。
 *   如果跑起来发现黑底透出来（customUI 没盖满），再来调 contentWidth/Height。
 */
// XComponentController / XComponentType 是 ArkUI 的全局声明（component/xcomponent.d.ts），
// 不从 @kit.ArkUI 导出，import 会报 10311006。直接用，别加进这一行。
import { PiPWindow, typeNode, UIContext } from '@kit.ArkUI';
import { common } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';
import { Bubble, BubbleNodeController, MAX_SHOW } from './PipBubbles';

export class PipManager {
  private static inst: PipManager = new PipManager();

  static get(): PipManager {
    return PipManager.inst;
  }

  private controller: PiPWindow.PiPController | undefined = undefined;
  private xc: XComponentController = new XComponentController();
  private xNode: typeNode.XComponent | undefined = undefined;
  private abilityCtx: common.UIAbilityContext | undefined = undefined;
  private msgs: Bubble[] = [];

  nodeCtl: BubbleNodeController = new BubbleNodeController();

  init(abilityCtx: common.UIAbilityContext, uiCtx: UIContext): void {
    this.abilityCtx = abilityCtx;
    if (this.xNode === undefined) {
      this.xNode = typeNode.createNode(uiCtx, 'XComponent', {
        type: XComponentType.SURFACE,
        controller: this.xc
      });
    }
  }

  /** 返回一句人看得懂的结果，页面直接显示，不吞异常。 */
  async start(): Promise<string> {
    const ctx = this.abilityCtx;
    const node = this.xNode;
    if (ctx === undefined || node === undefined) {
      return '失败：上下文没拿到，先回到页面再点一次';
    }
    // 两道门卫，顺序不能反（2026-12-14 借不到真机、要拿模拟器演示时补的）：
    // 先探系统有没有这项能力，再看开关开没开。
    // 只探开关不探能力的后果：模拟器上没有「智慧多窗」那一页，
    // isPiPEnabled() 照样返 false，报出来是「您把画中画关了」——
    // 人去设置里翻半天找不到，实际是这台机器根本没长这块能力。
    if (!canIUse('SystemCapability.Window.SessionManager')) {
      return '失败：这台设备（模拟器常见）没有画中画能力，换真机才能演';
    }
    if (!PiPWindow.isPiPEnabled()) {
      return '失败：这台机器的画中画被关了（设置 > 系统 > 智慧多窗）';
    }
    try {
      const cfg: PiPWindow.PiPConfiguration = {
        context: ctx,
        componentController: this.xc,
        templateType: PiPWindow.PiPTemplateType.VIDEO_PLAY,
        // 原来给的是 1000×1000，正方形。真机上看，三条短消息只占了下面一半，
        // 上面空出一大块米黄，还把桌面挡掉四成。压成 1000×640：
        // 窗口扁一半，字不缩，露出更多桌面内容。
        contentWidth: 1000,
        contentHeight: 640,
        customUIController: this.nodeCtl
      };
      this.controller = await PiPWindow.create(cfg, node);
      // 退到后台自动拉起小窗 —— 这是"切到微信它还在"的关键
      this.controller.setAutoStartEnabled(true);
      await this.controller.startPiP();
      return '成功：已启动，现在按 Home 键或切到别的应用试试';
    } catch (err) {
      const e = err as BusinessError;
      const msg = e.message === undefined ? '未知' : e.message;
      return '失败：' + e.code + ' / ' + msg;
    }
  }

  /** 推一条小智说的话 */
  say(text: string): void {
    this.push(new Bubble(text, false));
  }

  /** 推一条"老人说的"（右侧米黄气泡），和小智的话左右分开 */
  sayMine(text: string): void {
    this.push(new Bubble(text, true));
  }

  /**
   * 小窗底部那行状态：我在听 / 我想一下 / 我在说。
   * 老人切到微信后看不到主页面，全靠这一行知道能不能说话。
   */
  setMode(mode: number): void {
    this.nodeCtl.setMode(mode);
  }

  /**
   * 改写底部那行字，不动状态。用来喊「正在转为文字」——
   * 说完话到屏幕出字之间有一两秒纯等待，这段里状态还是「听」，
   * 但老人在等的是转文字，必须换一句话，否则他以为卡了。
   */
  setHint(text: string): void {
    this.nodeCtl.setHint(text);
  }

  /** 说话的音量 0~100。小窗底部那条线靠它弯。 */
  setLevel(v: number): void {
    this.nodeCtl.setLevel(v);
  }

  clear(): void {
    this.msgs = [];
    this.nodeCtl.setList([]);
  }

  async stop(): Promise<void> {
    // 小窗关了就别再每 80 毫秒重画那条线了
    this.nodeCtl.stopTicking();
    if (this.controller !== undefined) {
      try {
        await this.controller.stopPiP();
      } catch (err) {
        // 已经停了就算了
      }
    }
  }

  private push(b: Bubble): void {
    this.msgs.push(b);
    while (this.msgs.length > MAX_SHOW) {
      this.msgs.shift();
    }
    this.nodeCtl.setList(this.msgs);
  }
}
