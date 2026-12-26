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
- **🌌 360° Organic Neural CoT Graph（星际思维链神经网络 — 桌面独立悬浮窗 + 中控台双端同步）**：
  - **空心星环核心 × 广域外发光能量神经元**：告别死板的流程图方框与实心圆球——以中心空心深空「店铺星核」为原点，向 360° 自然辐射 **cubic-Bézier 光纤曲线**，每条活跃思维链自带 **双层发光（静态柔光晕染 + ~30fps 从根部向末梢循环流动的彗星光珠）**；
  - **动态紧迫度 Sizing & 跨议题突触**：节点随切片时间推进由小渐大，临期复盘（≤2 天 / 逾期）与回滚分支自动放大并亮起琥珀/玫红呼吸光环；共享 SKU/编号的议题自动生长虚线突触；回滚路径自然分叉出「已回滚废弃」虚线枝条；
  - **原生 PyQt6 无边框毛玻璃独立面板（`cot_panel_qt.py`）**：一键从胶囊栏神经图标展开，支持 `WDA_EXCLUDEFROMCAPTURE` 截屏隐身、拖拽平移、滚轮缩放、状态筛选与悬浮详情卡（假设 / 基线 / 达标 / 失败 / 迷你趋势曲线），直连 `POST /api/targets/{id}/memory` 实时执行 **成功结案 / 止损结案 / 恢复追踪**。
- **🧠 Continuous Chain-of-Thought Memory（三层连续店铺记忆 + 多轮议题推演）**：
  - **L1 静态身份**（自动沉淀店铺 ID 与映射口径，告别重复确认）+ **L2 昨日快照**（增量对比秒抓新增下架/违规）+ **L3 运营议题推演本**（通用覆盖调价 / 换图 / 改文案 / 调广告：**根因假设 → 改动前基线 → 每日趋势切片 → 失败回滚/假设修正 → 成功结案或止损清仓**）；
  - **三档执行落地核验**：自动对照后台实况与运营备注，精准区分「🟡 有理偏差（采纳进思维链）」「🟠 无说明偏差（轻核询）」「🔴 未落地预警」。
- **🚀 Unbounded Deep-Audit Engine（无损账本 + 导出解析 + 熔断护航）**：
  - **无损结构化账本（`audit_ledger`）+ 纯导航降噪**：每看一屏批量沉淀紧凑 SKU 指标卡片，纯展开菜单/关弹窗不污染上下文；跑上百步上下文依然轻快，**不丢数、绝不重看**；
  - **混合导出解析（`read_latest_download`）**：后台能导出的报表一键落盘后 0 视觉步数本地自动解析，导不出的流量指标一屏批量抄入账本；
  - **熔断器替代硬砍步数**：支持最高 **500 步**防死循环上限 + 连续 6 步无进展自动熔断，让 AI 自己跑完全流程后主动 `done`；
  - **结论先行说人话**：彻底拒绝官话套话、公式堆砌与甩锅式建议，直接输出分条可执行的操盘方案。
- **⚡ Autonomous Vision Planning & Batch Patrol**：
  - 静态红线前缀（吃满 **Prompt Caching**）+ `current_goal` 阶段规划 + **`0–1000` 归一化视觉坐标** + **本地帧差稳定检测** + 平台 `login_url` 直达；
  - **店铺级独立环境 & 一键批量巡检**：每家店独立配置 **本地浏览器 / 无痕 / 紫鸟 / VPS** 启动方式，支持胶囊下拉与计划弹窗双入口一键排队批量巡完计划内所有店铺。
- **🛡️ Physical-Level Anti-Interference & Dual Kill Switch**：
  - **`WDA_EXCLUDEFROMCAPTURE` 防截图**：悬浮球、HUD 与状态栏肉眼清晰可见，AI 视觉截屏 100% 隐身；
  - **Click-Through 状态栏**：巡检期间所有点击直接穿透到底层翻页/按钮，鼠标悬停自动平滑半透明；
  - **双保险全局急停**：自定义全局热键（默认 `Ctrl+Alt+S`）+ **写死万能物理 `Esc` 急停**（Win32 `WH_KEYBOARD_LL` 过滤 `LLKHF_INJECTED`，永不冲突且绝不误伤 AI 自己按 `Esc` 关弹窗）。
- **📊 Full-Trace Replay & Private Model Gateway**：
  - 巡检报告完整记录每步 **时间戳 + 阶段目标 + 模型发现 + 决策理由 + 可折叠原始返回 + 截图回放**，并支持一键按 `scan_id` 溯源该次巡检产出的全部任务；
  - 私有化中控台全界面智能保存状态管理（未改动暗灰禁用、改动高亮防误丢），无缝兼容 **Google Gemini** 与任意 **OpenAI 兼容接口**（GPT / Claude / DeepSeek / Qwen 等），裸域名自动补 `/v1`，支持联动生图模型产出高点击主图与批量 CSV。

---

## 📸 Interface Preview

### 360° Organic Neural CoT Network — 星际思维链神经网络（桌面独立面板 & 中控台双端同步）
<p align="left">
  <img src="docs/screenshots/neural_cot_showcase.png" alt="EcomDive 360° Organic Neural CoT Network" width="900" />
</p>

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
│       ├── cot_panel_qt.py    # Standalone 360° organic Neural CoT floating panel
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
