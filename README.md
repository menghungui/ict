# 银龄智声 · Yinling Zhisheng

面向**居家独居、基本自理、手机在手边**的老人的陪伴与办事助手原型。

- **小智（办事）**：查资料、查近期民生资讯、找官方网址、陪老人一步一步办（水电燃气缴费、话费、挂号、叫车等），只给入口和步骤，不代替操作。
- **小包（陪伴）**：接住情绪、聊家常、记住老人说过的人和病，把话头递回去。
- **安全兜底**：防骗（高危直接阻断 + 三问）、轻生/急症优先、症状追问与就医指路，只给 120 快捷号码与官方入口，不自动拨号、不假称已通知家属。
- **长辈社区**：求助/交流发帖、回应、点赞、举报、审核、反馈与投诉。
- **适老交互**：大字号、语音输入（ASR）、语音播报（TTS）、图片认字（OCR，只认字不猜图）。

> 华为 ICT 创新赛 · 赛道一　郑州西亚斯学院 · 扫皇大队

---

## 一、架构总览

```
老人（H5 页面 / 鸿蒙端）
        │  文字 / 语音（ASR 转文字）/ 图片（OCR 转文字）
        ▼
FastAPI 后端（ylzs-v2/v2api，同机还带一个主线后端 ylzs/backend）
        │  /api/v2/chat
        ▼
算法与规则层（ylzs/backend/algo，纯 Python 标准库）
  daybreak 跨天复位 → 健康/人物记忆抽取 → orchestrator 编排
  → service 办事状态机 → guard 安全守卫 → hospital 指路
  → symp 症状追问 → netinfo 联网查询 → 彩蛋/闲聊 → 兜底
  → elfsay 小包插话 → emotion/route 旁路标签
        │
        ├── 会话上下文：DCS Redis（失败退回进程内存，仅 1 worker）
        ├── 社区/反馈/通知：RDS MySQL（失败退回本地 JSON）
        ├── 语音：华为云 SIS（ASR / TTS）
        ├── 认字：华为云 OCR
        └── 大模型（可选）：华为云 MaaS，仅用于长回复的展示层改写
```

**关键设计原则**

1. **风险判断全部由规则与状态机完成**：防骗三问、急症识别、轻生优先、办事步骤、小包话术都不交给大模型自由生成。
2. **大模型只做“改写”**：配置了 `MAAS_API_KEY` 且回复较长/带结构时才调用，单次 8 秒超时、不重试，失败退回纯规则；数字被改掉则弃用改写结果。
3. **不假承诺**：不说“我这就打 120”“已通知家里人”；120 是号码按钮由老人自己按，家属提醒只是落一条记录。
4. **不代劳**：只做三件事——查资料、找官方网址、陪您办（老人自己点）。
5. **不给药名剂量、不下诊断、不说“没事/不要紧”**；记忆不给家属页面看，老人本人可查可删。

---

## 二、仓库结构

```
ylzs/                    算法与规则引擎 + 主线演示后端
  backend/algo/          算法与单测共 27 个 py 文件，仅用标准库（安全/办事/常识/情绪/小包话术）
  backend/               FastAPI 主线后端（8010 演示用）
  backend/static/        办事演示页与社区静态页
  docs/                  算法实现说明、算法接口契约

ylzs-v2/                 v2 产品（H5 前端 + 薄后端 + 部署 + 工具）
  v2api/                 FastAPI 薄后端（33 个路由）：对话/语音/认字/记忆/社区/反馈/通知/投诉
  web/                   原生 HTML/CSS/JS 适老前端（无框架、无构建步骤）
  deploy/                部署脚本、上传批处理、UI 自检与发布自检
  tools/                 各层评测、断言、性能与冒烟脚本
  docs/                  算法说明、评测结果、测试报告、联调核对
  README.md              交付说明（功能、环境、验收口径）

ylzs-harmony/            HarmonyOS 鸿蒙端（ArkTS：小窗陪伴、语音、后台录音）
  entry/src/main/ets/    页面、小窗、语音、接口封装
```

---

## 三、快速开始（本地）

运行环境：Python 3.10+（开发与线上使用 3.13 / 3.11 同一大版本族）；Node 仅前端自检需要。

### 1. 算法层单测（不联网、零第三方依赖）

```bash
cd ylzs/backend/algo
python test_orchestrator.py
```

其余 `test_*.py` 同理直接运行。

### 2. 启动 v2 后端（端口 8011）

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r ylzs/backend/requirements.txt
pip install -r ylzs-v2/v2api/requirements.txt
```

设置环境变量 `YLZS_ALGO` 指向算法层目录，例如：

```powershell
$env:YLZS_ALGO="D:\ylzs-release\ylzs\backend\algo"
```

```bash
cd ylzs-v2/v2api
python main.py 8011
```

启动后可访问 `http://127.0.0.1:8011/api/v2/health` 查看各存储与能力的真实状态（Redis / MySQL / ASR / OCR / 算法层是否就绪）。

### 3. 打开 H5 前端

```bash
cd ylzs-v2/web
python -m http.server 8020 --bind 127.0.0.1
```

浏览器打开 `http://127.0.0.1:8020/index.html`。默认请求同源 `/api/v2/`；本地分端口调试时在页面地址后加 `?api=http://127.0.0.1:8011`。未接后端时页面会降级为本地演示对话，不白屏。

### 4. 鸿蒙端

用 DevEco Studio 打开 `ylzs-harmony/`，把 `entry/src/main/ets/net/Api.ets` 里的 `BASE_URL`（默认占位 `http://YOUR_SERVER_HOST`）改成你的后端地址后编译运行。详见 `ylzs-harmony/README.md`。

---

## 四、配置

复制 `ylzs-v2/v2api/.env.example` 为 `ylzs-v2/v2api/.env`（已在 `.gitignore` 中，不会被提交），按需填写；不填的服务会自动降级，不会导致启动失败。

| 变量 | 用途 | 不填的后果 |
| --- | --- | --- |
| `REDIS_HOST/PORT/PASSWORD/DB` 或 `REDIS_URL` | 会话上下文（DCS Redis，key `ylzs:ctx:{sid}`，TTL 24h；长记忆 30 天） | 退回进程内存，重启丢会话，且只能单 worker |
| `RDS_HOST/PORT/USER/PASS/DB` | 社区帖子/回应/反馈/通知/投诉（RDS MySQL） | 退回本地 JSON 文件 |
| `SIS_AK/SK/PROJECT_ID/REGION` | 语音识别 ASR 与语音合成 TTS | `/api/v2/asr`、`/api/v2/tts` 返回 501，前端提示改用键盘 |
| `OCR_AK/SK/PROJECT_ID` | 图片认字 OCR（默认复用 `SIS_*`；独立账号需走系统环境变量，写在 `.env` 里不会被读取） | `/api/v2/ocr` 返回 501，不假装看懂 |
| `MAAS_API_KEY/ENDPOINT/MODEL` | 华为云 MaaS 展示层改写 | 纯规则模式，不调用大模型 |
| `MAAS_TIMEOUT` | 模型超时秒数（默认 8） | — |
| `OPS_TOKEN` | 投诉运维接口口令（请求头 `X-Ops-Token`） | 运维接口关闭 |
| `MODERATION_AI` | 发帖审核的模型层（默认关，`1` 开） | 只走词表规则审核 |
| `YLZS_ALGO` | 算法层目录 | 自动按相对路径查找 |

> `.env`、运行时数据、构建产物、截图与压缩包均已加入 `.gitignore`，不要提交。

### 测试与自检

- 算法模块：`ylzs/backend/algo/test_*.py`
- 业务规则与对话评测：`ylzs-v2/tools/eval_*.py`、`tools/smoke_*.py`、`tools/count_all.py`
- 前端 UI 断言：`ylzs-v2/deploy/check_ui.js`
- 说明：部分工具脚本沿用开发机原目录 `D:\ylzs-v2` 的绝对路径，换机器运行前请按本仓库实际路径调整。

---

## 五、说明与边界

- 本项目为竞赛与教学演示原型，**不是医疗器械**，不提供诊断、处方或用药剂量建议；身体不适请及时联系医生或拨打 120。
- 所有规则表与话术均为团队原创；第三方依赖仅为华为云各服务 SDK、FastAPI/Uvicorn、Redis/MySQL 驱动等，遵循各自开源许可。
- 仓库内已隐去服务器 IP、域名、个人联系方式与密钥；部署脚本中的 `YOUR_SERVER_HOST` / `example.com` 等占位符需替换为自有环境。
- 详细交付口径与验收说明见 `ylzs-v2/README.md`，算法细节见两个子项目的 `docs/`。
