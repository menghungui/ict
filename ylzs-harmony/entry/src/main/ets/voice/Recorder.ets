/**
 * 录音器：麦克风 → 16k/16bit/单声道 PCM → 标准 WAV。
 *
 * 为什么要有这个文件（而不是继续用 Core Speech Kit 的端侧引擎）：
 *   端侧引擎官方只支持中文普通话（SDK 的 `language` 只认 zh-CN）。
 *   方言识别只能走华为云 SIS，而 SIS 要的是完整音频文件，所以必须先录下来。
 *
 * 三个容易踩的点，写在代码里免得下次又忘：
 *   ① readData 回调里的 ArrayBuffer 会被系统复用。必须 buf.slice(0) 拷一份，
 *      否则后面全变成最后那 20 毫秒的声音。
 *   ② 录音要动态申请 ohos.permission.MICROPHONE。manifest 里声明只是"允许申请"，
 *      真正弹窗在页面里（Index.ets 已经申请了，这里不再重复弹）。
 *   ③ 服务端 SIS 只吃 16k/16bit/单声道，采样率写错会返回「识别结果为空」，
 *      而且不告诉你是采样率的问题。所以这三个值在文件顶部写死，别处不许改。
 */
import { audio } from '@kit.AudioKit';
import { BusinessError } from '@kit.BasicServicesKit';

const SR: number = 16000;   // 采样率，SIS 的 chinese_16k_* 模型串要求 16k
const CH: number = 1;       // 单声道
const BITS: number = 16;    // 16bit
const BYTES_PER_SEC: number = SR * CH * (BITS / 8);

/** 攒成标准 WAV。44 字节头 + PCM 数据，服务端直接塞 base64 就能送 SIS。 */
function toWav(chunks: Uint8Array[], dataLen: number): Uint8Array {
  const out: Uint8Array = new Uint8Array(44 + dataLen);
  const v: DataView = new DataView(out.buffer);
  const put = (off: number, s: string): void => {
    for (let i = 0; i < s.length; i++) {
      v.setUint8(off + i, s.charCodeAt(i));
    }
  };
  put(0, 'RIFF');
  v.setUint32(4, 36 + dataLen, true);          // 文件长度 - 8
  put(8, 'WAVE');
  put(12, 'fmt ');
  v.setUint32(16, 16, true);                    // fmt 块长度
  v.setUint16(20, 1, true);                     // 1 = PCM
  v.setUint16(22, CH, true);
  v.setUint32(24, SR, true);
  v.setUint32(28, SR * CH * (BITS / 8), true);  // 字节率
  v.setUint16(32, CH * (BITS / 8), true);       // 块对齐
  v.setUint16(34, BITS, true);
  put(36, 'data');
  v.setUint32(40, dataLen, true);

  let off: number = 44;
  for (let i = 0; i < chunks.length; i++) {
    out.set(chunks[i], off);
    off += chunks[i].length;
  }
  return out;
}

export class Recorder {
  private cap: audio.AudioCapturer | undefined = undefined;
  private chunks: Uint8Array[] = [];
  private dataLen: number = 0;
  private live: boolean = false;
  private lastRms: number = 0;

  /** 建引擎。重资源，整个 App 只建一次，后面复用。 */
  async open(): Promise<string> {
    if (this.cap !== undefined) {
      return '';
    }
    const info: audio.AudioStreamInfo = {
      samplingRate: audio.AudioSamplingRate.SAMPLE_RATE_16000,
      channels: audio.AudioChannel.CHANNEL_1,
      sampleFormat: audio.AudioSampleFormat.SAMPLE_FORMAT_S16LE,
      encodingType: audio.AudioEncodingType.ENCODING_TYPE_RAW
    };
    const capInfo: audio.AudioCapturerInfo = {
      source: audio.SourceType.SOURCE_TYPE_MIC,
      capturerFlags: 0
    };
    const opt: audio.AudioCapturerOptions = { streamInfo: info, capturerInfo: capInfo };
    try {
      this.cap = await audio.createAudioCapturer(opt);
      return '';
    } catch (err) {
      const e = err as BusinessError;
      return '麦克风打不开（' + e.code + '）';
    }
  }

  /** 开始录。返回空串表示已经在录。 */
  async start(): Promise<string> {
    const e0: string = await this.open();
    if (e0.length > 0) {
      return e0;
    }
    const c = this.cap;
    if (c === undefined) {
      return '麦克风没准备好';
    }
    this.chunks = [];
    this.dataLen = 0;
    this.lastRms = 0;
    this.live = true;
    c.on('readData', (buf: ArrayBuffer) => {
      if (!this.live) {
        return;
      }
      // 见文件头 ①：一定要拷，系统会复用这块内存
      const copy: Uint8Array = new Uint8Array(buf.slice(0));
      this.chunks.push(copy);
      this.dataLen += copy.length;
      this.lastRms = rmsOf(copy);
    });
    try {
      await c.start();
      return '';
    } catch (err) {
      const e = err as BusinessError;
      this.live = false;
      return '录音起不来（' + e.code + '）';
    }
  }

  /**
   * 当前音量（最近一帧的 RMS）。云端识别没有 VAD，靠这个判断「到底开没开口」。
   * 安静的房间约 50–200，说话约 800–4000。阈值在 CloudAsr 里定。
   */
  level(): number {
    return this.lastRms;
  }

  /** 已录了多少秒。用来兜住「一直不出声」的情况。 */
  seconds(): number {
    return this.dataLen / BYTES_PER_SEC;
  }

  /** 停录并返回 WAV。没录到东西就返回空数组（调用方据此判断「他没说话」）。 */
  async stop(): Promise<Uint8Array> {
    this.live = false;
    const c = this.cap;
    if (c !== undefined) {
      try {
        await c.stop();
      } catch (err) {
        // 已经停了就算了
      }
      try {
        c.off('readData');
      } catch (err) {
        // 忽略
      }
    }
    if (this.dataLen <= 0) {
      return new Uint8Array(0);
    }
    return toWav(this.chunks, this.dataLen);
  }

  /** 页面销毁才调。中途别关，关了下次要重新建，老人会等好几秒。 */
  async close(): Promise<void> {
    this.live = false;
    const c = this.cap;
    this.cap = undefined;
    if (c !== undefined) {
      try {
        await c.release();
      } catch (err) {
        // 忽略
      }
    }
  }
}

/** 16bit 小端 PCM 的 RMS。只算最近一帧，够判断有没有人说话。 */
function rmsOf(pcm: Uint8Array): number {
  const n: number = Math.floor(pcm.length / 2);
  if (n <= 0) {
    return 0;
  }
  let sum: number = 0;
  for (let i = 0; i < n; i++) {
    const lo: number = pcm[i * 2];
    const hi: number = pcm[i * 2 + 1];
    // 拼成有符号 16 位
    let s: number = (hi << 8) | lo;
    if (s > 32767) {
      s -= 65536;
    }
    sum += s * s;
  }
  return Math.sqrt(sum / n);
}
