# -*- coding: utf-8 -*-
"""把 Index.ets 的 build() 换成「首页 + 通话页」两屏。按行号替换 213..415。"""
import io
import sys

P = r"D:\ylzs-harmony\entry\src\main\ets\pages\Index.ets"

NEW = r'''  build() {
    Stack() {
      if (this.inTalk) {
        this.TalkView()
      } else {
        this.HomeView()
      }
    }
    .width('100%')
    .height('100%')
    .backgroundColor(C_BG)
  }

  // =========================================================================
  // 首页 —— 一屏一件事：点「小智陪伴」开始说话
  // =========================================================================
  @Builder
  private HomeView() {
    Column() {
      Image($rawfile('xiaozhi.svg'))
        .width(140)
        .height(140)
        .objectFit(ImageFit.Contain)
        .margin({ top: 46 })

      Text('小智')
        .fontSize(36)
        .fontWeight(FontWeight.Bold)
        .fontColor(C_INK)
        .margin({ top: 14 })

      Text('陪您说说话，陪您办点事')
        .fontSize(18)
        .fontColor(C_INK2)
        .margin({ top: 6 })

      // 方言：四个挤一行会截成「普…」，两行两列，点击区域也大一倍
      Row({ space: 8 }) {
        this.dialectBtn('普通话', 'mandarin')
        this.dialectBtn('四川话', 'sichuan')
      }
      .width('86%')
      .margin({ top: 24 })

      Row({ space: 8 }) {
        this.dialectBtn('粤语', 'cantonese')
        this.dialectBtn('上海话', 'shanghai')
      }
      .width('86%')
      .margin({ top: 8 })

      Blank().layoutWeight(1)

      // 整屏只有这一颗是大声的
      Button('小智陪伴')
        .width('86%')
        .height(92)
        .fontSize(30)
        .fontWeight(FontWeight.Bold)
        .fontColor('#FFFFFF')
        .backgroundColor(C_BRAND)
        .borderRadius(16)
        .onClick(() => {
          this.startTalk();
        })

      Text('点一下就开始说话，说完不用按')
        .fontSize(16)
        .fontColor(C_INK2)
        .margin({ top: 12 })

      Text('想边看微信边聊，进来点「小窗」')
        .fontSize(14)
        .fontColor('#8A8477')
        .margin({ top: 6, bottom: 28 })
    }
    .width('100%')
    .height('100%')
  }

  // =========================================================================
  // 通话页 —— 满屏，像接了个电话。进来小智先自己把三颗键讲一遍
  // =========================================================================
  @Builder
  private TalkView() {
    Column() {
      // 顶上这句是「连着」的证据。老人在通话里最怕的是「不知道还通不通」
      Row({ space: 8 }) {
        Row()
          .width(10)
          .height(10)
          .borderRadius(5)
          .backgroundColor(this.dotColor())
        Text(this.callState === CallState.Idle ? '还没连上' : '通话中')
          .fontSize(16)
          .fontColor(C_INK2)
          .fontWeight(FontWeight.Medium)
      }
      .width('100%')
      .padding({ left: 24, right: 24, top: 16 })

      Blank().layoutWeight(1)

      // 脸。说话时光晕变暖，老人不用读字就知道它在不在
      Column() {
        Image($rawfile('xiaozhi.svg'))
          .width(146)
          .height(146)
          .objectFit(ImageFit.Contain)
      }
      .width(190)
      .height(190)
      .justifyContent(FlexAlign.Center)
      .borderRadius(95)
      .backgroundColor(this.faceHalo())

      Text(this.status)
        .fontSize(26)
        .fontWeight(FontWeight.Medium)
        .fontColor(C_INK)
        .textAlign(TextAlign.Center)
        .padding({ left: 22, right: 22 })
        .margin({ top: 16 })

      // 波形：一开口就弯；没人说话时轻轻起伏，不是一根死棍
      Row() {
        ForEach(this.waveIdx, (i: number) => {
          this.waveBar(i)
        }, (i: number) => String(i))
      }
      .height(54)
      .margin({ top: 10 })

      if (this.note.length > 0) {
        Text(this.note)
          .fontSize(14)
          .fontColor(C_WARN)
          .textAlign(TextAlign.Center)
          .padding({ left: 24, right: 24 })
      }

      Blank().layoutWeight(1)

      // ── 刚才说了什么、小智答了什么 ─────────────────────────
      if (this.said.length > 0) {
        Text('您说：' + this.said)
          .fontSize(17)
          .fontColor(C_INK2)
          .textAlign(TextAlign.Center)
          .maxLines(2)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .padding({ left: 24, right: 24, bottom: 8 })
      }
      if (this.answer.length > 0) {
        Text(this.answer)
          .fontSize(20)
          .fontColor(C_INK)
          .lineHeight(30)
          .textAlign(TextAlign.Center)
          .maxLines(4)
          .textOverflow({ overflow: TextOverflow.Ellipsis })
          .padding({ left: 24, right: 24, bottom: 10 })
      }

      // 已经替老人做了的事。做了就必须让他看见，否则他会自己再拨一次
      if (this.acts.length > 0) {
        Column({ space: 8 }) {
          ForEach(this.acts, (s: string) => {
            Row({ space: 8 }) {
              Text('✓')
                .fontSize(17)
                .fontColor('#FFFFFF')
                .fontWeight(FontWeight.Bold)
              Text(s)
                .fontSize(19)
                .fontColor('#FFFFFF')
                .fontWeight(FontWeight.Medium)
            }
            .padding({ left: 18, right: 18, top: 10, bottom: 10 })
            .backgroundColor(C_HANG)
            .borderRadius(12)
          }, (s: string) => s)
        }
        .width('88%')
        .padding({ bottom: 10 })
      }

      // 说不出来就点：后端给的说法，点一下等于说了这句
      if (this.opts.length > 0) {
        Flex({ wrap: FlexWrap.Wrap, justifyContent: FlexAlign.Center }) {
          ForEach(this.opts, (s: string) => {
            Button(s)
              .fontSize(18)
              .height(50)
              .margin(4)
              .padding({ left: 18, right: 18 })
              .backgroundColor(C_CARD)
              .fontColor(C_INK)
              .borderWidth(1)
              .borderColor(C_LINE)
              .borderRadius(25)
              .onClick(() => {
                this.askByText(s);
              })
          }, (s: string) => s)
        }
        .width('92%')
        .padding({ bottom: 10 })
      }

      // ── 三颗键。每颗下面一行小字，老人不用猜 ────────────────
      Row({ space: 10 }) {
        Column({ space: 8 }) {
          Button('挂断')
            .width('100%')
            .height(84)
            .fontSize(23)
            .fontWeight(FontWeight.Bold)
            .fontColor('#FFFFFF')
            .backgroundColor(C_HANG)
            .borderRadius(14)
            .onClick(() => {
              this.stopTalk();
            })
          Text('说完就结束')
            .fontSize(13)
            .fontColor(C_INK2)
        }
        .layoutWeight(1)

        Column({ space: 8 }) {
          Button('小窗')
            .width('100%')
            .height(84)
            .fontSize(23)
            .fontWeight(FontWeight.Bold)
            .fontColor(C_INK)
            .backgroundColor(C_CARD)
            .borderWidth(2)
            .borderColor(C_LINE)
            .borderRadius(14)
            .onClick(() => {
              this.openPip();
            })
          Text('去微信也能说')
            .fontSize(13)
            .fontColor(C_INK2)
        }
        .layoutWeight(1)

        Column({ space: 8 }) {
          Button('再讲')
            .width('100%')
            .height(84)
            .fontSize(23)
            .fontWeight(FontWeight.Bold)
            .fontColor(C_INK)
            .backgroundColor(C_CARD)
            .borderWidth(2)
            .borderColor(C_LINE)
            .borderRadius(14)
            .onClick(() => {
              this.replay();
            })
          Text('没听清，再说一遍')
            .fontSize(13)
            .fontColor(C_INK2)
        }
        .layoutWeight(1)
      }
      .width('92%')
      .padding({ top: 8, bottom: 24 })
    }
    .width('100%')
    .height('100%')
  }

  @Builder
  private waveBar(i: number) {
    Column()
      .width(5)
      .height(this.barH(i))
      .borderRadius(3)
      .backgroundColor(this.callState === CallState.Idle ? '#CFC7B4' : C_BRAND)
  }

  /**
   * 每根波形条的高度。
   * 包络用 sin(π·i/(n-1))：两端钉死、中间最高，像被拨动的弦；
   * 直接给同一高度会变成"整排一起平移"，看着像加载条，不像人在说话。
   * 有真实音量就按音量，没有就用呼吸相位兜住 —— 静音时也不能是一根死棍。
   */
  private barH(i: number): number {
    const n: number = 15;
    const env: number = Math.sin(Math.PI * (i + 0.5) / n);
    const live: number = Math.min(100, this.wave) / 100;
    const idle: number = (Math.sin((this.breath + i * 2.4) * Math.PI / 18) + 1) / 2 * 0.26;
    const amp: number = Math.max(live, idle);
    return 8 + env * amp * 42;
  }

  /** 脸底下的光晕。听＝淡绿，说＝淡橘，等＝米灰。整体都很浅，不抢脸。 */
  private faceHalo(): string {
    if (this.callState === CallState.Listening) {
      return '#E9EFE5';
    }
    if (this.callState === CallState.Speaking) {
      return '#F8E8DE';
    }
    return '#F0EBDD';
  }

  private dotColor(): string {
    if (this.callState === CallState.Listening) {
      return C_OK;
    }
    if (this.callState === CallState.Speaking) {
      return C_BRAND;
    }
    return '#9A9488';
  }
'''

src = io.open(P, encoding="utf-8").read()
lines = src.split("\n")
# 定位 build() 起始与 bigLabel 结束
start = None
end = None
for i, ln in enumerate(lines):
    if ln.strip() == "build() {" and start is None:
        start = i
    if start is not None and ln.strip() == "private bigLabel(): string {":
        # 找这个方法的闭合大括号
        depth = 0
        j = i
        while j < len(lines):
            depth += lines[j].count("{") - lines[j].count("}")
            if depth == 0 and j > i:
                end = j
                break
            j += 1
        break

if start is None or end is None:
    print("定位失败", start, end)
    sys.exit(1)

print("替换行:", start + 1, "到", end + 1)
out = lines[:start] + NEW.rstrip("\n").split("\n") + lines[end + 1:]
io.open(P, "w", encoding="utf-8", newline="\n").write("\n".join(out))
print("新行数:", len(out))
