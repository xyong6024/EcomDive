# ⚡ EcomDive — 跨境电商版 Skydive

**EcomDive** 是一款面向跨境电商团队的 **AI 全自动视觉巡检与私有化运营协同系统**。

> **像 Skydive 一样接管桌面，用视觉大脑“真看真逛”你的店铺后台。**  
> 无需浏览器插件、无需店铺 API 授权、无需 CDP 注入——**AI 自己找窗口、自己查入口、自己跨模块深挖履约 / 流量 / 价格 / 财务结算异常**，把 30 分钟的人工巡店压缩成 **3 分钟全自动 AI 审计**，并直接产出可执行任务、定时提醒、成品主图与批量 CSV。

![License: MIT](https://img.shields.io/badge/License-MIT-cyan.svg)
![Python](https://img.shields.io/badge/Python-3.11+-blue.svg)
![UI](https://img.shields.io/badge/Desktop-PyQt6%20HUD-0ea5c9.svg)
![Deploy](https://img.shields.io/badge/Server-FastAPI%20%2B%20Docker-0f766e.svg)

---

## 📸 界面预览

### 1. 桌面悬浮呼吸球（点击丝滑伸展成胶囊）
<p align="left">
  <img src="docs/screenshots/orb.png" alt="EcomDive Floating Orb" width="160" />
</p>

### 2. AI Copilot 悬浮胶囊 + 对话抽屉（科技感透明玻璃 / 动态指向小尾巴）
<p align="left">
  <img src="docs/screenshots/copilot_drawer.png" alt="EcomDive AI Copilot Drawer" width="820" />
</p>

### 3. 私有化 NAS 老板中控台（全局 KPI 联动 / 多店多平台管理）
<p align="left">
  <img src="docs/screenshots/boss_console.jpg" alt="EcomDive Boss Console" width="900" />
</p>

---

## 🔥 为什么叫“跨境电商版 Skydive”？

- **🤖 AI 全自动视觉巡检（真 Computer-Use）**：基于纯 Win32 `SendInput` 物理鼠标/键盘，**0 插件、0 注入、0 封号风险**；支持 Amazon、SHEIN、Temu、Walmart、TikTok Shop、Wayfair、eBay、Cdiscount、AliExpress、Shopify 等多平台（含紫鸟防关联环境适配）。
- **🧠 自主规划，不走死板 SOP**：采用「静态红线前缀（吃满 Prompt Caching）+ 阶段性目标（`current_goal`）+ `0–1000` 归一化视觉坐标 + 本地帧差稳定检测」——找不到入口会自己开浏览器/换搜索引擎，遇加载会观察等待，**只有真正遇到登录/验证码才弹窗喊人**。
- **🛡️ 安全铁律：绝对只读 + 随时急停**
  - 允许浏览菜单、查价格/营销、搜索关键词、下载报表；拦截一切保存/发布/改价/下架等写入动作。
  - **防截图（`WDA_EXCLUDEFROMCAPTURE`）**：悬浮球、胶囊和提示栏肉眼可见，AI 截屏 100% 不可见。
  - **鼠标穿透状态栏**：巡检中点击直接穿透到底下翻页/按钮，鼠标靠近自动半透明。
  - **全局急停热键**：默认 `Ctrl+Alt+S`（可自定义），无需抢鼠标一秒叫停。
- **📚 AI 团队大脑：越用越聪明的经验库 + 动态资料库**
  - **硬经验 + 软经验隔离**：聊天输入 `@经验 ...` 直接入库，日常纠错自动提炼软经验并去重；严格区分「公司共享红线 > 个人打法手法」。
  - **多工作表动态检索**：上传成本表 / 海外仓表 / 规则文档（Excel / CSV / DOCX / PDF / MD / TXT），AI 在巡检中自主按条件查询并核算净利与补贴。
- **🎨 闭环交付：不只是找问题，直接给成品**
  - 巡检结束自动拆解 **今日任务 vs 定时提醒**，同步至老板中控台审核看板；
  - 支持调用生图模型（如 `gpt-image-2.6-sunburst` / Nano Banana）自动生成高点击主图与可上传 CSV 改价表。
- **🔒 100% 私有化部署**
  - 所有 LLM API Key、成本底表、店铺数据与巡检录像截图全部保存在公司内网 NAS，客户端零 Key 泄露。
  - 兼容 **Google Gemini** 与任意 **OpenAI 兼容网关**（GPT-6.x / Claude / DeepSeek / Qwen 等），裸域名自动补 `/v1`，内置重试与 Token 成本统计。

---

## 📁 项目结构

```text
EcomDive/
├── app/
│   ├── nas_server/            # 私有化中心服务 + 老板中控台 (FastAPI / SQLite)
│   │   ├── main.py            # API 与页面路由
│   │   ├── db.py              # 数据库结构与初始化
│   │   ├── llm_gateway.py     # 统一 AI 模型网关与经验提炼
│   │   ├── cost_calculator.py # 动态利润/成本核算与资料检索
│   │   ├── lingxing_sync.py   # 领星 ERP 3PL 适配器
│   │   ├── static/boss_console.html
│   │   ├── Dockerfile
│   │   └── docker-compose.yml
│   └── ops_client/            # Windows 桌面 AI 悬浮客户端 (PyQt6)
│       ├── hud_qt.py          # 单窗口真透明 HUD / 热键 / 穿透状态栏 / 托盘
│       ├── orb_thread.py      # 4× 超采样发光呼吸球
│       ├── inspector_engine.py # AI 全自动只读视觉巡检引擎
│       ├── config.template.json
│       └── build_exe.bat      # PyInstaller 一键打包脚本
├── docs/screenshots/          # 界面预览截图
└── physical_agent.py          # 纯 Win32 物理输入与安全急停原语
```

---

## 🚀 快速开始

### 1. 启动 NAS 中控台

```bash
cd app/nas_server
pip install -r requirements.txt
python main.py
```

或 Docker 一键启动：

```bash
cd app/nas_server
docker compose up -d
```

访问 `http://127.0.0.1:8088`，首次登录设置管理员密码，并在「**模型网关与充值**」填入你的 LLM API Key（推荐使用旗舰视觉模型获得接近真人的自主巡检体验）。

### 2. 启动桌面 AI 客户端（Windows）

```bash
cd app/ops_client
pip install -r requirements.txt
python main.py
```

首次启动填写 **NAS 地址、接入码与姓名** 即可连接（无需手动填店铺名，巡检时自动从后台识别）。  
客户端自动记住上次使用的 **主模型、生图模型、平台与无痕浏览器开关**。

---

## 📄 License

本项目采用 [MIT License](LICENSE) 开源。欢迎 Star ⭐、Fork 与 PR！
