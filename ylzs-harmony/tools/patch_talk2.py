# -*- coding: utf-8 -*-
"""替换 Index.ets 的 startCompanion/stopCompanion/finishCall 与 sayOne。"""
import io
import sys

P = r"D:\ylzs-harmony\entry\src\main\ets\pages\Index.ets"

NEW = r'''  // -------------------------------------------------------------------------
  // 通话：进满屏页 → 一直连着听 → 想缩下去点「小窗」
  // -------------------------------------------------------------------------
  private async startTalk(): Promise<void> {
    const ctx = this.getUIContext().getHostContext() as common.UIAbilityContext;
    if (this.running) {
      return;
    }

    const mic: boolean = await this.askMic(ctx);
    if (!mic) {
      this.status = '麦克风没同意，说话我听不见';
      return;
    }

    this.said = '';
    this.answer = '';
    this.opts = [];
    this.acts = [];
    this.lastSpeak = '';
    this.running = true;
    this.inTalk = true;
    this.startBreath();

    // 前台先把录音挂成长时任务，之后切微信、缩小窗都不会被系统掐掉
    this.note = await BgTask.begin(ctx);

    // 开场：小智先出声，顺便把三颗键讲一遍。这段走 Call 的问候，
    // 念完自动进听 —— 老人不需要再点任何东西。
    const e: string = await this.call.begin(INTRO, this.dialect);
    if (e.length > 0) {
      this.status = e;
      this.running = false;
      this.inTalk = false;
      this.stopBreath();
      await this.finishCall();
    }
  }

  /** 缩成小窗。老人要边看微信边聊的时候点它。 */
  private async openPip(): Promise<void> {
    if (!this.running) {
      this.status = '先点「小智陪伴」开始，再缩小窗';
      return;
    }
    const r: string = await PipManager.get().start();
    if (r.startsWith('失败')) {
      // 画中画被系统关了、或这台机器不支持 —— 原因直接显示在通话页上
      this.status = r;
      return;
    }
    this.status = '我在小窗里，您去微信也能喊我';
    // 小窗起来了先自报家门：老人不知道这个米黄小方块能干什么
    await this.call.aside(INTRO_PIP);
  }

  /** 没听清就点它：把上一句原话再说一遍，不用老人重新说一遍问题。 */
  private replay(): void {
    if (this.lastSpeak.length === 0) {
      this.status = '我还没说话呢，您先说一句';
      return;
    }
    this.call.aside(this.lastSpeak);
  }

  private async stopTalk(): Promise<void> {
    if (!this.running) {
      this.inTalk = false;
      return;
    }
    this.status = '好了，我先不打扰您';
    this.running = false;
    this.callState = CallState.Idle;
    this.inTalk = false;
    this.stopBreath();
    await this.call.end();
    await this.finishCall();
  }

  /** 关小窗、退长时任务。挂断的三条路（说再见 / 自己按 / 长时间没人说话）都走这里。 */
  private async finishCall(): Promise<void> {
    const ctx = this.getUIContext().getHostContext() as common.UIAbilityContext;
    await BgTask.end(ctx);
    this.tts.stop();
    await PipManager.get().stop();
  }
'''

src = io.open(P, encoding="utf-8").read()
lines = src.split("\n")


def find_func(name):
    for i, ln in enumerate(lines):
        if ln.strip().startswith("private async " + name):
            depth = 0
            for j in range(i, len(lines)):
                depth += lines[j].count("{") - lines[j].count("}")
                if depth == 0 and j > i:
                    return i, j
    return None, None


s1, e1 = find_func("startCompanion")
s2, e2 = find_func("sayOne")
if s1 is None or s2 is None:
    print("定位失败", s1, s2)
    sys.exit(1)

# 起点往上吃掉 startCompanion 上面的注释块
while s1 > 0 and (lines[s1 - 1].strip().startswith("//") or lines[s1 - 1].strip() == ""):
    s1 -= 1
# 终点往下吃掉 sayOne 后面的注释块（那是对 askByText 的说明，不能留空）
k = e2 + 1
if k < len(lines) and lines[k].strip() == "":
    k += 1
if k < len(lines) and lines[k].strip().startswith("/**"):
    while k < len(lines) and not lines[k].strip().endswith("*/"):
        k += 1
    k += 1

out = lines[:s1] + NEW.rstrip("\n").split("\n") + [""] + lines[k:]
print("替换", s1 + 1, "到", k, "新行数", len(out))
io.open(P, "w", encoding="utf-8", newline="\n").write("\n".join(out))
