<p align="center">
  <img src="docs/screenshots/hero_banner.png" alt="EcomDive Hero Banner" width="100%" />
</p>

# ⚡ EcomDive

**The AI-Native Autonomous Store Operator for Cross-Border E-Commerce.**  
**跨境电商版 Skydive — 基于纯视觉 Computer-Use 的全自动 AI 店铺巡检与运营决策中枢。**

> 无需浏览器插件、无需店铺 API 授权、无需 CDP 注入。  
> **EcomDive** 通过多模态视觉大模型 + 纯 Win32 物理输入接管桌面，像资深操盘手一样自主发现窗口、检索入口、跨模块深挖 **履约 / 流量 / 价格 / 财务结算** 异常，把 30 分钟的人工巡店压缩为 **3 分钟 AI 全自动深度审计**，并闭环交付可执行工单、定时提醒、主图素材与批量 CSV。

![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)
![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)
![Desktop](https://img.shields.io/badge/Desktop-PyQt6%20HUD-0ea5c9.svg)
![Backend](https://img.shields.io/badge/Control%20Plane-FastAPI%20%2B%20Docker-0f766e.svg)

---

## ⚡ 技术优势：为什么说是「跨境电商版 Skydive」？

| 维度 | 传统 ERP / 爬虫插件 | 固定脚本 RPA | **EcomDive（AI 视觉智能体）** |
| :--- | :--- | :--- | :--- |
| **接入方式** | 必须申请 API 授权 / 装插件 | 绑定 DOM / XPath 选择器 | **0 插件、0 授权、0 注入（纯视觉 + 物理鼠键）** |
| **风控安全** | 插件指纹/接口限流易关联 | 易被前端反爬与改版打断 | **纯 Win32 `SendInput` 物理操作，默认严格只读** |
| **跨平台泛化** | 每家平台重写一套对接 | 改版即失效、维护成本极高 | **多模态大脑直看屏幕，天然覆盖 10+ 跨境平台** |
| **异常处理** | 遇弹窗/缺路径直接报错 | 卡死在固定步骤 | **自主换搜索引擎 / 切标签 / 遇登录触发人工接管** |
| **知识进化** | 规则写死在代码里 | 不具备业务理解能力 | **硬/软双层经验库 + 动态成本表检索，越用越聪明** |

### 核心工程亮点
- **🧠 Continuous Chain-of-Thought Memory（三层连续店铺记忆 + 多轮议题推演）**：
  - **L1 静态身份**（自动沉淀店铺 ID 与映射口径，告别重复确认）+ **L2 昨日快照**（增量对比秒抓新增下架/违规）+ **L3 运营议题推演本**（通用覆盖调价 / 换图 / 改文案 / 调广告：**根因假设 → 改动前基线 → 每日趋势切片 → 失败回滚/假设修正 → 成功结案或止损清仓**）；
  - **三档执行落地核验**：自动对照后台实况与运营备注，精准区分「🟡 有理偏差（采纳进思维链）」「🟠 无说明偏差（轻核询）」「🔴 未落地预警」。
- **⚡ Autonomous Vision Planning**：采用「静态红线前缀（吃满 **Prompt Caching**）+ `current_goal` 阶段目标规划 + **`0–1000` 归一化视觉坐标** + **本地帧差稳定检测** + 平台 `login_url` 直达 + 店铺级 **本地浏览器 / 无痕 / 紫鸟 / VPS** 独立启动」，告别死等与跑偏，兼顾深度与低 Token 消耗。
- **🛡️ Physical-Level Anti-Interference**：
  - **`WDA_EXCLUDEFROMCAPTURE` 防截图**：悬浮球、HUD 与状态栏肉眼清晰可见，AI 视觉截屏 100% 隐身；
  - **Click-Through 状态栏**：巡检期间所有点击直接穿透到底层翻页/按钮，鼠标悬停自动平滑半透明；
  - **Global Kill Switch**：默认 `Ctrl+Alt+S` 系统级全局急停（支持自定义），无需抢鼠标一秒中止。
- **🔒 Private-First Model Gateway**：所有 API Key、成本底表与巡检记录 100% 驻留私有节点（客户端零密钥落地），无缝兼容 **Google Gemini** 与任意 **OpenAI 兼容接口**（GPT / Claude / DeepSeek / Qwen 等），裸域名自动补 `/v1`，内置重试与 Token 成本追踪。
- **🎨 End-to-End AI Deliverables**：巡检完成后自动拆解当日工单与未来节点提醒，支持联动生图模型（如 `gpt-image-2.6-sunburst` / Nano Banana）产出高点击主图与批量 CSV。

---

## 📸 Interface Preview

### Continuous Chain-of-Thought — 多轮思维链推理与执行闭环
<p align="left">
  <img src="docs/screenshots/cot_architecture.png" alt="EcomDive Continuous Chain-of-Thought Network" width="900" />
</p>

### Floating Orb — 常驻桌面发光呼吸球（透明无边框 / 4× 超采样）
<p align="left">
  <img src="docs/screenshots/orb.png" alt="EcomDive Floating Orb" width="128" />
</p>

### AI Copilot HUD — 透明玻璃悬浮胶囊与对话抽屉
<p align="left">
  <img src="docs/screenshots/copilot_drawer.png" alt="EcomDive AI Copilot Drawer" width="820" />
</p>

### Private Control Plane — 私有化数据决策看板
<p align="left">
  <img src="docs/screenshots/boss_console.png" alt="EcomDive Control Plane" width="900" />
</p>

---

## 📁 Architecture

```text
EcomDive/
├── app/
│   ├── nas_server/            # Private Control Plane & Data Hub (FastAPI / SQLite WAL)
│   │   ├── main.py            # REST API & Control Plane routing
│   │   ├── db.py              # Schema, migrations & audit logs
│   │   ├── llm_gateway.py     # Unified LLM/Vision/Image gateway & distiller
│   │   ├── cost_calculator.py # Unit economics & dynamic document query engine
│   │   ├── lingxing_sync.py   # 3PL / ERP adapter
│   │   ├── static/boss_console.html
│   │   ├── Dockerfile
│   │   └── docker-compose.yml
│   └── ops_client/            # Windows Desktop AI HUD (PyQt6)
│       ├── hud_qt.py          # Translucent HUD, hotkey, click-through pill & tray
│       ├── orb_thread.py      # 4x supersampled ULW_ALPHA breathing orb
│       ├── inspector_engine.py # Autonomous read-only visual inspection loop
│       ├── config.template.json
│       └── build_exe.bat      # PyInstaller packaging script
├── docs/screenshots/          # UI showcase assets
└── physical_agent.py          # Pure Win32 physical input & failsafe primitives
```

---

## 🚀 Quick Start

### 1. Deploy Control Plane (Server / Docker)

```bash
cd app/nas_server
pip install -r requirements.txt
python main.py
```

Or with Docker Compose:

```bash
cd app/nas_server
docker compose up -d
```

打开 `http://127.0.0.1:8088`，首次访问设置管理员密码，并在 **模型网关** 中配置 LLM / Vision / Image API Key（推荐使用旗舰视觉模型以获得最佳自主巡检表现）。

### 2. Run Desktop HUD Client (Windows)

```bash
cd app/ops_client
pip install -r requirements.txt
python main.py
```

首次启动填写 **服务地址、接入码与成员姓名** 即可接入（店铺信息在巡检时自动从平台后台识别）。客户端自动持久化上次选用的 **主模型、生图模型、目标平台与无痕浏览器偏好**。

---

## 📄 License

Released under the [MIT License](LICENSE). Stars ⭐, Issues & PRs are welcome!
