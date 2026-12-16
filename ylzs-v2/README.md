# 银龄智声 · 交付说明（README）

> 华为 ICT 创新赛 · 赛道一　｜　郑州西亚斯学院　扫皇大队
> 版本 `b55b85d2`（2026-12-09 部署）　｜　文档更新 2026-12-10

---

## 一、这是什么

一套给**居家独居、基本自理、手机在手边**的老人用的陪伴系统，两个角色：

- **小智**：办事。查资料、找官方网址、陪着他自己点。水电缴费、挂号、叫车都只给入口，不代操作。
- **小包**：陪伴。情绪接住、家常话、把话头递回去。夜里睡不着也有人应。

一句话概括技术路线：**对话不调大模型，取句不生成**。整条链路是规则引擎，一句话 6 毫秒，同输入同输出，因此可以被 1,402 项断言逐条验证。华为云的 AI 只用在**耳朵和眼睛**（SIS 听、OCR 看）。

**公网入口**

| 地址 | 用途 |
| --- | --- |
| `https://YOUR_DOMAIN:8443/` | 主入口（HTTPS，证书有效期至 2027-02-28） |
| `http://YOUR_SERVER_HOST/` | 备用入口（HTTP 80） |

---

## 二、运行环境

| 位置 | 配置 |
| --- | --- |
| 开发机 | Windows 11 · Python **3.13.14** · VS Code · DevEco Studio · Git Bash |
| 服务器 | 华为云 ECS，Ubuntu 22.04 · Python **3.11** · uvicorn（**恒 `--workers 1`**） · nginx |
| 云服务 | RDS MySQL（社区／留言／家属码）· DCS Redis（会话）· SIS（语音）· OCR（文字）· MaaS（兜底，默认不调用） |
| 鸿蒙端 | HarmonyOS SDK（DevEco Studio 构建 HAP）· ArkTS |

> **开发和线上必须是同一个 Python 大版本族**（3.11 与 3.13 的 `match`、类型注解差异会在部署那天才炸）。
> **有状态的地方只允许一个进程**：多开一个 worker，两位老人同时说话，话术轮换各转各的，同一句就撞。

---

## 三、依赖清单

### 3.1 Python（`backend/requirements.txt`，逐行核对）

```
fastapi>=0.115
uvicorn[standard]>=0.32
redis>=5.0                # 华为云 DCS；不装则退回进程内存
pymysql>=1.1              # 华为云 RDS MySQL；不装则退回本地 JSON
cryptography>=42.0        # MySQL 8 caching_sha2_password 必需
huaweicloudsdkcore>=3.1.0
huaweicloudsdksis>=3.1.0  # 语音识别／合成
huaweicloudsdkocr>=3.1.0  # 拍照认字（2026-12-10 补入，此前漏列）
```

**算法层 `backend/algo/` 只用 Python 标准库，零第三方依赖** —— 这条是有意为之，保证算法在任何机器上拷过去就能跑。

### 3.2 前端

**零第三方**。原生 HTML／CSS／JS，无框架、无构建步骤、无 CDN、无内嵌字体。老人手机不用先下一个 200 KB 的框架。

### 3.3 鸿蒙端

HarmonyOS SDK 自带（ArkTS／ArkUI），无第三方 ArkTS 库。

### 3.4 开发期工具（不随作品分发）

`jsdom`（页面自检）、`python-docx`＋`lxml`（生成 Word 文档）。完整协议清单见 `docs/原创及开源合规声明.md`。

---

## 四、目录结构

```
ylzs-v2/
├─ web/          H5 二十二页（老人端、家属端、社区、设置、诊断页）＋ assets/
├─ v2api/        后端接口（29 个 .py，21,013 行）· main.py 是入口
├─ deploy/       pack.sh 打包 · deploy.sh 部署 · verify_live.sh 九项自检 · check_ui.js
├─ tools/        29 套断言 ＋ _chain.py（本地链路，必须与 main.py 同步）＋ count_all.py
├─ docs/         技术方案 · 测试报告 · 作品介绍 · 合规声明 · 剧本与评测记录
└─ README.md     本文件
```

算法层在 **`D:\ylzs\backend\algo`**（27 个 .py，9,204 行），部署时随包拷到服务器 `/opt/ylzs/backend/algo`。
鸿蒙端在 **`D:\ylzs-harmony`**（15 个 `.ets`，约 3,600 行），单独用 DevEco Studio 构建，不进 H5 包。

---

## 五、本地跑起来

```bash
# 1. 起后端（8011）
cd D:/ylzs-v2
./.venv/Scripts/python.exe -m uvicorn v2api.main:app --host 127.0.0.1 --port 8011 --workers 1

# 2. 起前端（另开一个终端）
cd D:/ylzs-v2/web
python -m http.server 8020 --bind 127.0.0.1
# 浏览器开 http://127.0.0.1:8020/index.html
```

> Windows 上要用分号传多路径：`PYTHONPATH="A;B"`。
> 连不上后端会自动降级为本地演示对话，不白屏、不报错。

**跑一遍验收（约 3–5 分钟）**

```bash
cd D:/ylzs-v2
YLZS_ALGO=D:/ylzs/backend/algo PYTHONPATH="D:/ylzs-v2/tools/_fakestack" \
  ./.venv/Scripts/python.exe tools/count_all.py
# 期望末行：29 套 1402 项 0 失败
```

`tools/_fakestack` 是为「本机没装 fastapi 也能跑 main.py 的断言」准备的替身栈，不是 mock 业务逻辑。

---

## 六、部署到 ECS（七步，含判据）

```bash
# ① 打包（本机）
cd D:/ylzs-v2 && bash deploy/pack.sh

# ② 先看字节数（scp 失败时脚本照样跑完，解出来的是上一个包）
ls -l deploy/ylzs-pkg.tar.gz

# ③ 上传（本机，需输密码，屏幕不回显）
cd D:/ylzs-v2/deploy && scp ylzs-pkg.tar.gz deploy.sh root@YOUR_SERVER_HOST:/opt/

# ④ 登录（提示符从 绿柳@ 变成 root@ 才是进去了）
ssh root@YOUR_SERVER_HOST

# ⑤ 核包（服务器）
ls -l /opt/ylzs-pkg.tar.gz && md5sum /opt/ylzs-pkg.tar.gz

# ⑥ 部署（服务器，3–5 分钟，看「包自检：<字节数>，包内版本 <提交号>」）
bash /opt/deploy.sh /opt/ylzs-pkg.tar.gz

# ⑦ 验生效（服务器）
cat /opt/ylzs/web/version.txt     # 首行提交号须与包内一致
bash /opt/verify_live.sh          # 九项
```

> **只有 `md5` 与 `version.txt` 都对上，才算真换成了新包。** `deploy.sh` 不校验版本，scp 失败也照常打印「页面已就位」。
> nginx 实际读的是 `/var/www/ylzs/web`，不是 `/opt/ylzs/web`。

---

## 七、模型依赖

| 项 | 说明 |
| --- | --- |
| 服务 | 华为云 ModelArts MaaS，标准接口 `https://api.modelarts-maas.com/v2/chat/completions` |
| 模型 | `deepseek-v4.1-flash-1017`（线上 `/healthz` 的 `models` 字段可查） |
| 用途 | **兜底对话**，不是主链路。主链路由规则引擎完成，不调模型 |
| 密钥 | 存在服务器环境变量，**不在源码、不在交付包**（`v2api` 内无密钥） |
| 语音 | SIS：识别＋合成，服务端默认音色（实测只有一种） |
| 文字识别 | OCR：拍照认字、单据、药盒 |

> 答辩口径：**不调大模型不是做不到，是为了「可复现、可断言、零幻觉」**。老人等不了三秒，说错一句他就不敢再开口。

---

## 八、开源组件与协议

直接依赖 8 个（FastAPI MIT／uvicorn BSD-3／redis-py MIT／PyMySQL MIT／cryptography Apache-2.0 或 BSD-3／华为云 SDK ×3 Apache-2.0）＋ Python 标准库（PSF）。
**无 GPL／AGPL／LGPL 传染性组件**；前端零第三方。

逐项清单、内容来源、隐私口径、许可范围，见 **`docs/原创及开源合规声明.md`**。

---

## 九、码道 CodeArts 使用说明

| 项 | 实际 |
| --- | --- |
| 工具 | 华为云码道 CodeArts 代码智能体（VS Code 扩展，Vibe-Coding） |
| 生成范围 | 算法五模块：`timeparse`、`triage`、`vitals`、`style`、`antifraud`（初版 3,503 行／143 用例；现 3,634 行／166 用例） |
| 未生成 | 算法另四份（首启引导／日报／模型封装／信息流）、全部 `v2api` 接口、H5 页面、鸿蒙端 |
| 工程目录 | `D:\ylzs\.codeartsdoer` |
| 留存证据 | 《银龄智声》码道 CodeArts 使用记录（提示词原文、行数、用例数、遇到的问题、时间线 11-07 至 11-08） |
| 整仓托管 | `git remote add codearts <仓库地址>` → `git push -u codearts master`，不改一行代码 |

---

## 十、验收数字（全部现场跑，不手抄）

| 指标 | 数值 | 怎么来 |
| --- | --- | --- |
| 断言 | **29 套 1,402 项 0 失败** | `python tools/count_all.py` |
| 十轮横测 | 185 组 × 10 轮，0 问题 | `tools/eval_multi.py` |
| 六段剧本竖测 | 37 轮，0 问题 | `tools/eval_drama.py` |
| 单句耗时 | P95 ≤ 7 ms | `docs/性能测试-基线.md` |
| 代码规模 | 算法 9,204 行 ＋ 后端 21,013 行 | `wc -l` |
| 话术 | 规则 185 条、固定话术 603 句 | 导入 `social.RULES` 现数 |
| 缺陷记录 | **D-01 至 D-89**，每条写了「为什么没早发现」 | `docs/测试报告.md`、`docs/多轮剧本-20261209.md` |

> 每个断言都要能**故意弄红**（带反证）。报绿之前先证明脚本真跑完了 —— 我们踩过「脚本崩了报 0 失败」的坑。

---

## 十一、已知限制（不藏）

1. **真人样本少**：只有 2026-11 养老院六人观察，未做规模化实测；画像结论不作市场规模引用。
2. **24 小时长稳态未跑**：目前最长连续会话为测试用的十轮×185 组，未验证一天以上的内存与会话增长。
3. **鸿蒙端未真机装 HAP**：ArkTS 代码完成、构建通过，但未在真机安装验证（团队无测试机）。
4. **语音只有一种音色**：云端 SIS 走服务端默认音色；端侧可调语速（说「说慢点」当场生效），但**不能分角色换音色**，小智冷／小包热靠话术区分。
5. **存储降级**：RDS 白名单未打通时社区数据退回本地 JSON；Redis 不可用时会话退回进程内存（重启丢会话，且只能 1 worker）。
6. **规则引擎覆盖面有限**：域外话题落兜底池，靠「第四层：从记忆里挑一件具体的小事」续话；不如大模型能聊，但不会编。
7. **老人端不做登录**：有意为之，不是缺陷。要让一个八十岁的人先注册账号，他就不用。

---

## 十二、联系

郑州西亚斯学院　扫皇大队

---

> 仓库总览、目录说明与本地启动步骤见仓库根目录 `README.md`。
> 本文件面向评委与验收；开发版面向自己人。
