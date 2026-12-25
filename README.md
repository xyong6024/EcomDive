# EcomDive

**EcomDive** 是一款面向跨境电商团队的**私有化 AI 店铺巡检与运营协同系统**。采用「**NAS 老板中控台 + 桌面悬浮呼吸球客户端**」双端架构，所有大模型 API Key、成本底表与业务数据均保留在公司内网。

> 客户端内置**纯物理鼠标只读视觉巡检引擎**，无需浏览器插件或店铺授权，即可自主浏览 Amazon、SHEIN、Temu、Walmart 等多平台后台，自动识别店铺并深挖履约、流量、价格与结算异常；结合多表动态资料库与**共享经验库**（支持 `@经验` 硬规则直通、软经验自动提炼与公司/个人隔离），一键生成可执行任务、定时提醒及成品主图/CSV。内置防截图、鼠标穿透状态栏与全局热键急停，让 AI 安全高效融入日常电商运营管理。

## ✨ 核心特性

- **双端私有化架构**
  - **NAS 中控台 (`app/nas_server`)**：FastAPI + SQLite WAL + Docker 一键部署，统一保管所有 LLM Key、平台经济规则、资料库、任务池、巡检日报与审计日志。
  - **桌面悬浮客户端 (`app/ops_client`)**：单窗口真透明 PyQt6 HUD + `ULW_ALPHA` 发光呼吸球，丝滑弹性展开、系统托盘与开机自启。
- **自主视觉只读巡检 (`inspector_engine.py` + `physical_agent.py`)**
  - 基于纯 Win32 `SendInput` 物理鼠标/键盘，**0 CDP 注入、0 浏览器插件**，严格只读防误操作。
  - `0–1000` 归一化视觉坐标 + 本地帧差稳定检测 + 阶段性目标（`current_goal`）驱动。
  - 支持 **无痕/常规浏览器切换**、安全导航快捷键（`ctrl+tab` / `alt+tab` / `f5` / `esc`）及自主搜索兜底。
  - 登录/验证码自动弹出便签请求人工配合。
- **安全与体验打磨**
  - **防截图 (`WDA_EXCLUDEFROMCAPTURE`)**：悬浮窗与提示栏肉眼可见、AI 截屏完全不可见。
  - **鼠标穿透提示栏**：巡检中所有点击直接穿透到底下翻页/按钮，鼠标靠近自动半透明。
  - **全局急停热键**：默认 `Ctrl+Alt+S`（可在客户端 `⚙` 自定义），无需抢鼠标即可秒停。
  - **偏好记忆**：自动记住上次使用的主模型、生图模型、平台与无痕开关。
- **团队协同与知识沉淀**
  - **硬经验 + 软经验隔离**：聊天输入 `@经验 ...` 直接入个人库，软经验自动提炼去重；支持公司共享红线 > 个人打法手法优先级与回收站。
  - **动态资料库**：上传多 Sheet Excel / CSV / DOCX / PDF / MD / TXT，AI 自主按列名/条件检索。
  - **灵活模型网关**：支持官方 Gemini 与任意 OpenAI 兼容接口（裸域名自动补 `/v1`），内置调用重试与成本统计。

## 📁 项目结构

```text
EcomDive/
├── app/
│   ├── nas_server/          # 私有化中心服务 + 老板中控台 (FastAPI / SQLite)
│   │   ├── main.py          # API 与页面路由
│   │   ├── db.py            # 数据库结构与初始化
│   │   ├── llm_gateway.py   # 统一模型网关与经验提炼
│   │   ├── cost_calculator.py
│   │   ├── lingxing_sync.py # 领星 ERP 适配器
│   │   ├── static/boss_console.html
│   │   ├── Dockerfile
│   │   └── docker-compose.yml
│   └── ops_client/          # Windows 桌面悬浮客户端 (PyQt6)
│       ├── hud_qt.py        # HUD / 托盘 / 热键 / 穿透状态栏
│       ├── orb_thread.py    # 发光呼吸球线程
│       ├── inspector_engine.py # 自主视觉只读巡检引擎
│       ├── config.template.json
│       └── build_exe.bat    # PyInstaller 打包脚本
└── physical_agent.py        # 纯 Win32 物理输入与安全急停原语
```

## 🚀 快速开始

### 1. 启动 NAS 中控台

```bash
cd app/nas_server
pip install -r requirements.txt
python main.py
```

或使用 Docker：

```bash
cd app/nas_server
docker compose up -d
```

打开浏览器访问 `http://127.0.0.1:8088`，首次登录设置管理员密码，并在「模型网关与充值」配置你的 LLM API Key。

### 2. 启动桌面客户端（Windows）

```bash
cd app/ops_client
pip install -r requirements.txt
python main.py
```

首次启动填写 NAS 地址、接入码与姓名即可连接（**无需手动配置店铺名**，巡检时自动从后台识别）。

## 📄 License

本项目采用 [MIT License](LICENSE) 开源。
