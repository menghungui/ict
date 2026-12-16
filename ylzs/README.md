# ylzs · 算法与规则引擎（主线）

本目录是「银龄智声」的算法与规则层，以及配套的演示后端。

- `backend/algo/`：对话编排与各层规则，**只使用 Python 标准库**，零第三方依赖。
  - 入口：`orchestrator.handle_turn(utterance, context, use_llm=None)`
  - 安全优先：防骗（`antifraud.py`）→ 轻生 → 急症/分诊（`triage.py`、`orchestrator`）→ 其他业务层
  - 其他模块：`guard.py`（安全守卫与话术护栏）、`style.py`（展示层改写，失败退回规则）、`service.py`（办事状态机，v2 使用）、`official_sites.py`（官网白名单）、`maas.py`（可选的 MaaS 调用封装）
  - 单测：`python test_orchestrator.py`，其余 `test_*.py` 同理，全部离线可跑
- `backend/`：FastAPI 主线演示后端（`main.py`、`session_store.py`），依赖见 `requirements.txt`
- `backend/static/`：办事演示与社区静态页
- `docs/`：`算法实现说明.md`、`算法接口契约.md`

完整配置项与启动方式见仓库根目录 `README.md`；`backend/.env.example` 只列出大模型相关变量，其余（Redis / RDS / SIS / OCR）见 `ylzs-v2/v2api/.env.example`。
