# -*- coding: utf-8 -*-
"""识图接口的契约测试（不用真密钥，也能每次部署前跑一遍）。

为什么单独一套：识图这条路最容易「看着能用、其实不通」——
  · 前端把 data:image/jpeg;base64, 整个串发上来，后端忘了剥前缀 → 401/400
  · 华为云没认出字时回的是空列表，后端当成成功 → 老人看到「读了 0 个字」
  · 图太大没拦住 → nginx 先回一页 HTML 413，前端 JSON 解析不了，只剩一句「认不出来」
  · 没配密钥时应回 501（能力没开通），不是 502（调失败了）——
    前端靠这两个码决定说「这个版本还认不了图」还是「稍后再试」

这套用 monkeypatch 换掉真正调华为云那一步，只验：
    「前端发的东西 → 接口收得住 → 各个失败分支给对码 → 成功时字段齐」
真调华为云那一步由部署后的 deploy/verify_live.sh 负责（它手上有真 AK/SK）。

跑：python tools/eval_ocr.py
"""
import base64
import os
import struct
import sys
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "v2api"))
os.environ.setdefault("YLZS_ALGO", os.path.join(os.path.dirname(ROOT), "ylzs", "backend", "algo"))

PASS = 0
FAIL = 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s" % name)
    else:
        FAIL += 1
        print("  FAIL %s%s" % (name, ("  ← " + extra) if extra else ""))


def png(w, h):
    """造一张纯白 PNG（不引第三方库，服务器上也能跑）。"""
    def ch(t, d):
        c = t + d
        return struct.pack(">I", len(d)) + c + struct.pack(">I", zlib.crc32(c) & 0xffffffff)
    ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff" * (w * 3) for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", ihdr)
            + ch(b"IDAT", zlib.compress(raw)) + ch(b"IEND", b""))


def main():
    try:
        import ocr
        import main as app_main
        from fastapi.testclient import TestClient
    except Exception as e:  # noqa: BLE001
        print("  跳过：本机没装 fastapi / httpx（%s）" % e)
        return 0

    cli = TestClient(app_main.app)
    img = "data:image/png;base64," + base64.b64encode(png(120, 40)).decode()

    real_avail, real_read = ocr.available, ocr.read

    # ① 成功：多行要按行给回来（单据的「项目 / 金额」分两行，粘成一行就白读）
    ocr.available = lambda: True
    ocr.read = lambda image_b64, quick=True: (
        "您的银行卡被冻结\n请拨打 010-1234 解冻\n卡里余额 3000 元", "")
    r = cli.post("/api/v2/ocr", json={"image": img})
    d = r.json() if r.status_code == 200 else {}
    ok(r.status_code == 200, "认出来 → 200")
    ok(d.get("ok") is True, "返回体带 ok:true")
    ok(len(d.get("lines") or []) == 3, "按行返回（3 行）", str(d.get("lines")))
    ok("冻结" in (d.get("text") or ""), "文字原样回传，不改写")

    # ② data: 前缀要能被剥掉 —— 前端发的一定带前缀，SDK 只收裸 base64。
    #    直接测 ocr._bare：真正剥前缀的那一句在 read() 里，patch 掉 read 就测不着了。
    ok(ocr._bare("data:image/jpeg;base64,AAAA") == "AAAA",
       "data:image/jpeg;base64, 前缀被剥掉了")
    ok(ocr._bare("data:application/pdf;base64,BBBB") == "BBBB", "PDF 的 data: 前缀也剥")
    ok(ocr._bare("  CCCC\n") == "CCCC", "裸 base64 原样保留（顺手去掉首尾空白）")

    # ③ 图里没字 → 422（不是 200 空串，也不是 502）
    ocr.read = lambda image_b64, quick=True: ("", "图里没认出字")
    r = cli.post("/api/v2/ocr", json={"image": img})
    ok(r.status_code == 422, "图里没字 → 422", str(r.status_code))
    ok("说一句这是什么" in r.json().get("detail", ""), "422 的话是「您说一句这是什么」")

    # ④ 空图 → 400；⑤ 超大 → 413
    ok(cli.post("/api/v2/ocr", json={"image": ""}).status_code == 400, "没收到图 → 400")
    big = "x" * (14 * 1024 * 1024)
    ok(cli.post("/api/v2/ocr", json={"image": big}).status_code == 413, "超过 13MB → 413")

    # ⑥ 没配 AK/SK → 501（能力没开通），不能是 502（调失败了）
    ocr.available = lambda: False
    ocr.status = lambda: {"sdk": True, "ak": False, "sk": False, "project_id": False}
    r = cli.post("/api/v2/ocr", json={"image": img})
    ok(r.status_code == 501, "没配密钥 → 501（不是 502）", str(r.status_code))
    ok("密钥" in r.json().get("detail", ""), "501 说清缺什么")

    # ⑦ 只配 AK/SK、没配 project_id 也要说清楚 —— 这一条是「发了图认不出」的真凶
    ocr.status = lambda: {"sdk": True, "ak": True, "sk": True, "project_id": False}
    r = cli.post("/api/v2/ocr", json={"image": img})
    ok(r.status_code == 501 and "project_id" in r.json().get("detail", ""),
       "缺 project_id 时点名 project_id（否则只会看到「认不出来」）")

    # ⑧ 三件套齐了才算可用
    ocr.available = lambda: False
    ocr.status = lambda: {"sdk": True, "ak": True, "sk": True, "project_id": True}
    r = cli.post("/api/v2/ocr", json={"image": img})
    ok(r.status_code == 501, "三件套齐了但我们判不可用时仍是 501，不假装看懂")

    ocr.available, ocr.read = real_avail, real_read

    # ⑨ 真调用失败时，错误码要翻成人话（health 的 last_why 给人看）
    try:
        h = ocr._human("ModelArts.4204", "x")
        ok("开通" in h, "4204 翻成「服务还没开通」", h)
        ok(ocr._human("UNKNOWN.CODE", "原始原因") == "原始原因",
           "不认识的码原样回，不瞎翻")
    except AttributeError:
        ok(False, "ocr._human 不存在（错误码翻译丢了）")

    print("\n合计 %d 项，未通过 %d 项" % (PASS + FAIL, FAIL))
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
