/**
 * 后台长时任务（录音类型）。
 *
 * 为什么必须有它：
 *   老人点「陪我去办」之后会切到微信，我们的 App 就退到后台了。
 *   鸿蒙的硬规矩是「应用在后台不得使用麦克风」，
 *   除非声明了 audioRecording 长时任务并真的把它启动起来。
 *   module.json5 里已经声明 backgroundModes:["audioRecording"]，
 *   这里负责运行时启动 / 停止。
 *
 * 副作用（官方要求，绕不开）：通知栏会出现一条「正在录音」，
 * 用户删掉通知，这个任务就停了，麦克风也就断了。
 */
import { backgroundTaskManager } from '@kit.BackgroundTasksKit';
import { wantAgent, WantAgent, common } from '@kit.AbilityKit';
import { BusinessError } from '@kit.BasicServicesKit';

export class BgTask {
  private static on: boolean = false;

  /** 返回空串表示起来了。 */
  static async begin(ctx: common.UIAbilityContext): Promise<string> {
    if (BgTask.on) {
      return '';
    }
    try {
      const info: wantAgent.WantAgentInfo = {
        wants: [{
          bundleName: ctx.abilityInfo.bundleName,
          abilityName: ctx.abilityInfo.name
        }],
        actionType: wantAgent.OperationType.START_ABILITY,
        requestCode: 1
      };
      const agent: WantAgent = await wantAgent.getWantAgent(info);
      await backgroundTaskManager.startBackgroundRunning(
        ctx,
        backgroundTaskManager.BackgroundMode.AUDIO_RECORDING,
        agent
      );
      BgTask.on = true;
      return '';
    } catch (err) {
      const e = err as BusinessError;
      return '后台陪同没起来（' + e.code + '），切到微信后可能听不见您说话';
    }
  }

  static async end(ctx: common.UIAbilityContext): Promise<void> {
    if (!BgTask.on) {
      return;
    }
    try {
      await backgroundTaskManager.stopBackgroundRunning(ctx);
    } catch (err) {
      // 已经停了就算了
    }
    BgTask.on = false;
  }
}
