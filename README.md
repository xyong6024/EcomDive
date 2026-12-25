# ⚡ EcomDive

**The AI-Native Autonomous Store Operator for Cross-Border E-Commerce.**  
**跨境电商版 Skydive — 新一代 AI 全自动视觉巡检与运营决策中枢。**

> 无需浏览器插件、无需店铺 API 授权、无需 CDP 注入。  
> **EcomDive** 通过纯视觉 Computer-Use 引擎像真人一样观察并操作多平台后台，自主完成窗口发现、入口检索、跨模块排查与利润核算，将 30 分钟的人工巡店压缩为 **3 分钟全自动 AI 深度审计**，并直接交付可执行工单、定时提醒、主图素材与批量 CSV。

![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)
![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)
![Desktop](https://img.shields.io/badge/Desktop-PyQt6%20HUD-0ea5c9.svg)
![Backend](https://img.shields.io/badge/Control%20Plane-FastAPI%20%2B%20Docker-0f766e.svg)

---

## 📸 Interface Preview

### Floating Orb — 常驻桌面发光呼吸球
<p align="left">
  <img src="docs/screenshots/orb.png" alt="EcomDive Floating Orb" width="160" />
</p>

### AI Copilot HUD — 透明玻璃悬浮胶囊与对话抽屉
<p align="left">
  <img src="docs/screenshots/copilot_drawer.png" alt="EcomDive AI Copilot Drawer" width="820" />
</p>

### Private Control Plane — 私有化数据决策看板
<p align="left">
  <img src="docs/screenshots/boss_console.jpg" alt="EcomDive Control Plane" width="900" />
</p>

---

## 🔥 Core Capabilities

### 1. Autonomous Computer-Use（零插件纯视觉巡检）
- 基于纯 Win32 `SendInput` 物理输入原语，**0 浏览器插件、0 调试协议注入、0 风控侵入**；
- 原生适配 Amazon、SHEIN、Temu、Walmart、TikTok Shop、Wayfair、eBay、Cdiscount、AliExpress、Shopify 等主流平台（含紫鸟防关联环境）；
- 采用 **Static Prefix（吃满 Prompt Caching）+ `current_goal` 阶段目标规划 + `0–1000` 归一化视觉坐标 + 本地帧差稳定检测**——自主寻路、自动切标签或开启浏览器检索入口，仅在登录 / 验证码等关键节点触发 **Human-in-the-Loop** 协同。

### 2. Defense-in-Depth Safety（默认只读与物理级防干扰）
- **Strict Read-Only**：自由浏览菜单、检索关键词、查阅价格/营销/财务报表与下载数据；自动拦截保存、发布、改价、下架等写入动作；
- **Anti-Capture (`WDA_EXCLUDEFROMCAPTURE`)**：悬浮球、HUD 与状态栏肉眼清晰可见，AI 视觉截屏 100% 隐身；
- **Click-Through Status Pill**：巡检期间鼠标点击直接穿透至底层翻页/按钮，悬停自动平滑半透明；
- **Global Kill Switch**：默认 `Ctrl+Alt+S` 系统级全局急停（支持自定义），无需抢夺鼠标即可瞬时中止。

### 3. Self-Evolving Knowledge & Data Engine（团队经验与动态资料库）
- **Dual-Tier Playbooks**：支持 `@经验 ...` 硬规则直通与对话软经验自动提炼去重，严格遵循 `共享红线 > 个人打法` 优先级并支持回收站审计；
- **Dynamic Schema Query**：接入多工作表 Excel / CSV / DOCX / PDF / MD / TXT，巡检过程中由 AI 自主按字段与条件检索并完成确定性利润/补贴核算；
- **End-to-End Deliverables**：自动拆解当日工单与未来节点提醒，支持联动生图模型（如 `gpt-image-2.6-sunburst` / Nano Banana）产出高点击主图与批量改价 CSV。

### 4. Private-First & Model-Agnostic（100% 私有化部署与模型网关）
- 所有 API Key、成本底表、业务数据与巡检录像截图均驻留私有节点，桌面客户端 **零密钥落地**；
- 统一网关兼容 **Google Gemini** 与任意 **OpenAI 兼容接口**（GPT / Claude / DeepSeek / Qwen 等），支持裸域名自动补 `/v1`、退避重试与 Token 成本追踪。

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
