/**
 * 后端唯一出口。
 *
 * 换服务器地址只改 BASE_URL 这一行，别的地方不许再写 IP。
 * 线上现在还是 http，等域名备案过了换成 https://你的域名，本文件不用动别的。
 *
 * 接口事实（对照 backend/main.py）：
 *   POST /api/chat   入参 { text, session_id, scene }
 *                    出参 { replies:[{ final_text, speak_text, kind }], blocked, session_id }
 *   上屏用 final_text，播报用 speak_text，两者不能混 —— 这是后端的硬约定。
 */
import { http } from '@kit.NetworkKit';
import { BusinessError } from '@kit.BasicServicesKit';

export const BASE_URL: string = 'http://YOUR_SERVER_HOST';

/** 一轮对话的结果，页面只认这三个字段。 */
export class Turn {
  show: string = '';
  speak: string = '';
  blocked: boolean = false;
  ok: boolean = true;
  /** 后端给的可点说法。老人说不出来时，点一下就等于说了这句。 */
  options: string[] = [];
  /** 后端说「已经做了」的事（打 120、通知家属）。必须让老人看见，否则他不知道做没做。 */
  actions: string[] = [];
  /**
   * 小窗信号（2026-12-05 与后端约定）：`ask` 这一轮在问要不要开、
   * `yes` 他已经答应了该开窗、`no` 他说不用。
   * 空串＝这一轮跟小窗无关。
   *
   * 为什么不让端侧自己解析话术：话术改一个字，端侧就静默失效；
   * 而且「答应」的判定只有一处 —— 在 social.py 的 _say_pip_yes 里。
   * 端侧再判一遍就是第二套真源，两边不一致时老人听见的和看见的会打架。
   */
  pip: string = '';
}

/** 把动作工具名翻成一句人话。不认识的直接不显示，别把工具名丢给老人。 */
function actTexts(list: ActionItem[] | undefined): string[] {
  const out: string[] = [];
  if (list === undefined) {
    return out;
  }
  for (const item of list) {
    const tool: string = item.tool === undefined ? '' : item.tool;
    if (tool === 'emergency_120') {
      out.push('正在拨打 120');
    } else if (tool === 'notify_family') {
      out.push('已给家里人发消息');
    } else if (tool === 'call') {
      out.push('正在拨号');
    } else if (tool === 'reminder') {
      out.push('已经记到「记一下」里了');
    }
  }
  return out;
}

interface ReplyItem {
  final_text?: string;
  speak_text?: string;
  kind?: string;
  options?: string[];
  pip?: string;
}

interface ActionItem {
  tool?: string;
}

interface ChatResp {
  replies?: ReplyItem[];
  blocked?: boolean;
  session_id?: string;
  actions?: ActionItem[];
}

/** /api/v2/asr 的回包：{ ok, text, dialect } */
interface AsrResp {
  ok?: boolean;
  text?: string;
  dialect?: string;
}

export class Api {
  /**
   * 说一句话，拿回一句答复。
   * 任何异常都转成人话塞进 show，不往上抛 —— 老人不需要看懂错误码。
   */
  static async chat(text: string, sessionId: string): Promise<Turn> {
    const t = new Turn();
    const req = http.createHttp();
    try {
      // 走 v2 的对话接口，不是主线的 /api/chat。
      // 主线没有急症前哨、没有防骗兜底、也没有「你叫什么名字」这类开场回答，
      // 问什么都会落到「您说，我听着呢。」——真机上已经踩过。两者的入参与回包一样，
      // 换路径即可。语音识别那条 /api/v2/asr 本来就在 8011 上。
      const res = await req.request(BASE_URL + '/api/v2/chat', {
        method: http.RequestMethod.POST,
        header: { 'Content-Type': 'application/json' },
        extraData: JSON.stringify({ text: text, session_id: sessionId, scene: 'main' }),
        // 通话里等 20 秒等于死机。12 秒还没回就按「没连上」处理，让他重说一句。
        connectTimeout: 5000,
        readTimeout: 12000
      });
      if (res.responseCode !== 200) {
        t.ok = false;
        t.show = '我这边没连上（' + res.responseCode + '），过会儿再试';
        t.speak = t.show;
        return t;
      }
      const body = JSON.parse(res.result as string) as ChatResp;
      const list: ReplyItem[] = body.replies === undefined ? [] : body.replies;
      if (list.length === 0) {
        t.ok = false;
        t.show = '我没听明白，您再说一遍';
        t.speak = t.show;
        return t;
      }
      t.show = list[0].final_text === undefined ? '' : list[0].final_text;
      t.speak = list[0].speak_text === undefined ? t.show : list[0].speak_text;
      t.blocked = body.blocked === true;
      t.options = list[0].options === undefined ? [] : list[0].options;
      t.pip = list[0].pip === undefined ? '' : list[0].pip;
      t.actions = actTexts(body.actions);
      return t;
    } catch (err) {
      const e = err as BusinessError;
      t.ok = false;
      t.show = '网络不太顺，您再说一次';
      t.speak = t.show;
      return t;
    } finally {
      req.destroy();
    }
  }

  /**
   * 语音识别（华为云 SIS，走 8011 的 /api/v2/asr）。
   *
   * dialect 决定用哪套模型串，**方言只在北京四支持**：
   *   mandarin 普通话 / sichuan 四川话 / cantonese 粤语 / shanghai 上海话
   *
   * 认出来的字放在 show 里，ok=false 时 show 是一句给老人看的话。
   * 注意这里不走 /api/chat —— 那个是主线的对话接口，和识别是两回事。
   */
  static async asr(audioB64: string, dialect: string): Promise<Turn> {
    const t = new Turn();
    const req = http.createHttp();
    try {
      const res = await req.request(BASE_URL + '/api/v2/asr', {
        method: http.RequestMethod.POST,
        header: { 'Content-Type': 'application/json' },
        extraData: JSON.stringify({ audio: audioB64, fmt: 'wav', dialect: dialect }),
        // 识别比对话慢：录完还要上传 + 云端跑模型，给到 15 秒
        connectTimeout: 5000,
        readTimeout: 15000
      });
      if (res.responseCode !== 200) {
        t.ok = false;
        t.show = '我没听清，您再说一遍';
        t.speak = t.show;
        return t;
      }
      const body = JSON.parse(res.result as string) as AsrResp;
      const text: string = body.text === undefined ? '' : body.text;
      if (text.length === 0) {
        t.ok = false;
        t.show = '我没听清，您再说一遍';
        t.speak = t.show;
        return t;
      }
      t.show = text;
      t.speak = text;
      return t;
    } catch (err) {
      const e = err as BusinessError;
      t.ok = false;
      t.show = '网络不太顺，您再说一次';
      t.speak = t.show;
      return t;
    } finally {
      req.destroy();
    }
  }
}

/**
 * 把一句话切成小窗塞得下的短句。
 *
 * 小窗一条气泡两行、约 14 个字，后端的话是给全屏 H5 写的，动辄四五十字。
 * 不切就会全是省略号。切句比截断好：老人读到的每一句都是完整的。
 */
export function pieces(text: string, max: number = 14): string[] {
  const out: string[] = [];
  const clean: string = (text === undefined || text === null) ? '' : text.replace(/\s+/g, '');
  if (clean.length === 0) {
    return out;
  }
  const parts: string[] = clean.split(/[。！？；，、,.!?;]/);
  for (let i = 0; i < parts.length; i++) {
    let p: string = parts[i];
    if (p.length === 0) {
      continue;
    }
    while (p.length > max) {
      out.push(p.substring(0, max));
      p = p.substring(max);
    }
    if (p.length > 0) {
      out.push(p);
    }
  }
  if (out.length === 0) {
    out.push(clean);
  }
  // 小窗最多露 5 条，一次说超过 4 句就没人看得过来
  return out.length > 4 ? out.slice(0, 4) : out;
}
