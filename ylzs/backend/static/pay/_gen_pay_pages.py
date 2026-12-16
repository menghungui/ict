# -*- coding: utf-8 -*-
"""生成缴费类静态演示页：电费 / 水费 / 燃气费 / 话费。

四个页面结构一致，只有户号、单位、金额、文案不同，所以用模板生成，
避免手写四遍造成细节漂移。
"""

import os

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)))

TPL = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1">
<title>{title}</title>
<link rel="stylesheet" href="common.css">
</head>
<body>

<div class="topbar">
  <button class="back" onclick="history.length>1?history.back():window.close()" aria-label="返回">←</button>
  <h1>{title}</h1>
</div>

<div id="stage">
  <div class="card">
    <span class="label">{account_label}</span>
    <div class="value">{account}</div>
    <div class="hint">{org}</div>
  </div>

  <div class="card">
    <span class="label">本期应缴</span>
    <div class="amount"><span class="unit">元</span>{amount}</div>
    <div class="hint">{detail}</div>
  </div>

  <div class="card">
    <span class="label">缴费金额</span>
    <div class="choices" id="choices">
{choice_buttons}
    </div>
  </div>

  <div class="card">
    <button class="btn" onclick="pay()">确认缴费</button>
  </div>

  <div class="tip">
    {tip}
  </div>
</div>

<div id="doneBox" class="done">
  <div class="mark">✓</div>
  <div class="big">缴费成功</div>
  <div class="sub" id="doneAmount">已缴 {amount} 元</div>
  <div class="sub">{done_note}</div>
  <button class="btn ghost" onclick="history.length>1?history.back():window.close()">返回小智</button>
</div>

<div class="footer-note">银龄智声 · 生活办事演示页</div>

<script>
  var picked = "{amount}";
  document.getElementById("choices").addEventListener("click", function (e) {{
    var btn = e.target.closest(".choice");
    if (!btn) return;
    [].forEach.call(this.children, function (c) {{ c.classList.remove("on"); }});
    btn.classList.add("on");
    picked = btn.dataset.v;
  }});

  function pay() {{
    document.getElementById("stage").style.display = "none";
    document.getElementById("doneAmount").textContent = "已缴 " + picked + " 元";
    document.getElementById("doneBox").classList.add("show");
    window.scrollTo(0, 0);
  }}
</script>
</body>
</html>
"""

PAGES = [
    dict(
        file="electricity.html",
        title="交电费",
        account_label="户号",
        account="0216 ****  7381",
        org="张桂兰　国网河南省电力公司",
        amount="86.40",
        detail="用电 128 度　账期 2026-10-01 至 2026-10-31",
        presets=["86.40", "100", "200"],
        tip="这个页面是演示页面，不会真的扣钱。真实使用时，这里接国网缴费通道。",
        done_note="电费已到账，下次出账会提前提醒您",
    ),
    dict(
        file="water.html",
        title="交水费",
        account_label="户号",
        account="0731 ****  2245",
        org="张桂兰　郑州市自来水公司",
        amount="32.60",
        detail="用水 9 吨　账期 2026-10-01 至 2026-10-31",
        presets=["32.60", "50", "100"],
        tip="这个页面是演示页面，不会真的扣钱。真实使用时，这里接自来水公司缴费通道。",
        done_note="水费已到账，下次出账会提前提醒您",
    ),
    dict(
        file="gas.html",
        title="交燃气费",
        account_label="户号",
        account="1105 ****  6072",
        org="张桂兰　郑州华润燃气",
        amount="54.00",
        detail="用气 18 立方　账期 2026-10-01 至 2026-10-31",
        presets=["54.00", "100", "150"],
        tip="这个页面是演示页面，不会真的扣钱。真实使用时，这里接燃气公司缴费通道。",
        done_note="燃气费已到账，用气安全，做完饭记得关阀",
    ),
    dict(
        file="phone.html",
        title="充话费",
        account_label="手机号",
        account="138 ****  6921",
        org="张桂兰　中国移动",
        amount="50.00",
        detail="当前余额 12.30 元　本月套餐 38 元",
        presets=["50", "100", "200"],
        tip="这个页面是演示页面，不会真的扣钱。真实使用时，这里接运营商充值通道。",
        done_note="话费已到账，余额变动会有短信提醒",
    ),
]

for page in PAGES:
    buttons = "\n".join(
        '      <button class="choice{}" data-v="{}">{}</button>'.format(
            " on" if i == 0 else "", v, v
        )
        for i, v in enumerate(page["presets"])
    )
    html = TPL.format(choice_buttons=buttons, **{k: v for k, v in page.items() if k != "file"})
    path = os.path.join(OUT, page["file"])
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)
    print("已生成", page["file"], len(html), "字节")
