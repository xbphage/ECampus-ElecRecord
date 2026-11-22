<div align="center">

# ⚡ YiElec (易电宝) / ElecRecord

### 专为高校「易校园 / 校服宝」打造的轻量级宿舍电费监控、累计Bug纠偏与 PushPlus 微信通知系统

[![Python Version](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Tests: 22 Passed](https://img.shields.io/badge/tests-22%2F22%20passed-brightgreen.svg)](docx/测试报告.md)
[![Push Service: PushPlus](https://img.shields.io/badge/push-PushPlus-orange.svg)](https://www.pushplus.plus/)
[![Platform: YiCampus](https://img.shields.io/badge/platform-%E6%98%93%E6%A0%A1%E5%9B%AD%20%2F%20%E6%A0%A1%E6%9C%8D%E5%AE%9D-red.svg)](https://application.xiaofubao.com)

[核心特性](#-核心特性) • [项目取名建议](#-项目取名建议) • [算法原理](#-核心算法与工作流) • [快速开始](#-快速上手指南) • [配置说明](#-配置说明-env) • [自动化部署](#-自动化部署windows--linux) • [测试报告](#-测试验证)

</div>

---

## 💡 背景与痛点

高校宿舍采用「易校园 / 校服宝」水电缴费系统时，常常面临以下痛点：
1. **余额不透明，经常猝不及防断电**：校方不提供主动预警，经常在深夜打游戏或吹头发时突然欠费跳闸断电。
2. **当天日耗电无法实时获取**：接口当天仅能拿到电费剩余余额，真实的单日用电量往往次日或多日后才会归档生成。
3. **接口偶发严重的「服务器累计消费量 Bug」**：查询历史用电（`queryUsageRecord`）时，校方接口偶尔下发高达 200~300 度的“累计计数器”而非当日实际用电，直接将用电报表冲成天文数字。
4. **电脑关机或停机导致数据断层**：若几天没开机，传统脚本由于缺乏自愈机制，会在下次启动时将多天用量畸形归入一天。

**YiElec (易电宝)** 针对上述问题而生，采用 **「先推断、后修正」** 与 **「滑动窗口累计 Bug 自动纠偏算法」**，秒级轻量运行，实现全自动的电费核算与微信推送。

---

## 🏷️ 项目取名建议

本仓库代码成熟、功能完整，您可以根据发布渠道选择以下推荐项目命名：

| 推荐名称 | 英文标识 | 适用场景与风格 | 寓意特点 |
| :--- | :--- | :--- | :--- |
| **易电宝** ⭐ *(首选推荐)* | **YiElec** | 开源社区 / GitHub 仓库 | 贴合「易校园」，直观、好记、亲切，像余额宝一样守护宿舍电费 |
| **校电卫士** | **VoltCampus** | 极客开源 / 校园实用工具 | 突出“预警”与“守护断电”的安全感，专业沉稳 |
| **易校园电费管家** | **YiCampus-ElecRecord** | 功能性 / 搜索友好 | 关键词权重高，易于被搜寻易校园接口的同学精准检索 |
| **寝电通** | **DormPower** | 宿舍神器 / 室友群共享 | 突出寝室多室友共享预警（2291 Topic）特色，接地气 |
| **易电推** | **YiPowerPush** | 开发者工具 | 强调基于 PushPlus 的微信通知与数据处理流水线 |

---

## ✨ 核心特性

- 🧠 **先推断、后修正 (Predict & Reconcile)**：
  - 当日运行：依据前后两次余额变动推断当日用电与累计值；
  - 次日及未来：自动批量拉取校方官方日结数据，精准纠偏与回补历史，刷新累计基线。
- 🛠️ **滑动窗口消除服务器累计 Bug**：
  - 遇到大于 20 度的服务器累积计数器时，自动利用区间滑动窗口还原真实单日耗电；
  - 内置重置检测状态机，平稳处理电表重置与计数异常，杜绝脏数据污染月度均值。
- 🔄 **断点自愈与离线多天自动补齐**：
  - 放假、电脑关机或定时任务数日未执行时，下次开机自动全量回溯对齐，无缝补齐缺失天数。
- 💳 **电费充值（缴费）智能识别**：
  - 自动识别电费充值事件，正确标记 `paid=True`，杜绝余额上升导致负数用量的统计错误。
- 📅 **跨月自动重置与多维统计**：
  - 每月 1 号月累计自动归零，并按月内有效天数精确计算日均用电与总均用电。
- 📢 **PushPlus 响应式账单 & 室友共享预警**：
  - **常规账单**：每日早晨推送精致清爽的 HTML 移动端用电卡片；
  - **📈 最近 30 天余额趋势矢量图**：原生纯 SVG 曲线图嵌入，清晰展示余额走势、0 度欠费红线与充值跳跃点；
  - **📋 最近 10 天每日电费明细表**：明确标注各日数据属性为「正确值」(官方归档实际耗电) 或「推测值」(前后余额差)；
  - **💳 充值增加精准核算**：电费增加时清晰显示具体增加度数（如「充值增加 +269.87 度」），彻底取代单一模糊的「充值中」；
  - **紧急低电告警**：低于阈值（如 20 度）自动触发醒目警报卡片，并可定向推送到专属 **群组编码（如 2291）**，提醒全寝室友及时缴费；
  - **接入官方提醒**：自动提取易校园接口返回的官方人工结算咨询电话与地点。
- ⚡ **短平快执行（秒级退出，非后台死循环常驻）**：
  - 单次运行仅耗时 1~2 秒，执行完毕立即退出，绝不长期霸占系统内存与 CPU。
- 🔒 **严格的安全与隐私保护**：
  - 敏感凭证全部移入 `.env`，配合 `.gitignore` 彻底杜绝个人 Cookie、Token 及寝室信息泄露。

---

## 📐 核心算法与工作流

```mermaid
flowchart TD
    Start["外部定时任务启动 (例如早晨 08:30)"] --> Step1["加载 .env 环境变量与数据库"]
    Step1 --> Step2["调用 queryUsageRecord 批量拉取历史用量"]
    Step2 --> Step3{"是否存在历史缺失或未确认记录?"}
    Step3 -- 是 --> Step4["滑动窗口算法纠偏累计 Bug<br/>按时间升序回填并自愈历史记录"]
    Step3 -- 否 --> Step5["跳过历史回补"]
    Step4 --> Step6["刷新 ElecLast 真实基线"]
    Step5 --> Step6
    Step6 --> Step7["调用 queryRoomSurplus 获取当前最新余额"]
    Step7 --> Step8{"余额是否显著增加?"}
    Step8 -- 是 --> Step9["判定为充值 (paid=True, infer_day=None)"]
    Step8 -- 否 --> Step10["推算今日消耗 = 上次余额 - 本次余额"]
    Step9 --> Step11["核算月累计、总累计与日均值 (支持同一天幂等更新)"]
    Step10 --> Step11
    Step11 --> Step12["生成精美 HTML 账单与状态分析"]
    Step12 --> Step13{"余额是否低于阈值 (如 20 度)?"}
    Step13 -- 否 --> Step14["仅向个人推送常规每日用电账单"]
    Step13 -- 是 --> Step15["向专属 Topic 群组 (如 2291) 发送紧急断电警报卡片"]
    Step14 --> End["保存数据并安全退出进程 (总耗时约 2 秒)"]
    Step15 --> End
```

### 服务器累计消费量 Bug 解算公式

将历史记录按日期升序排列，对于相邻的两个累计异常点 $A$（累计值 $C_A$）和 $B$（累计值 $C_B$），中间所有天数为 $k \in (A, B)$，各天实际耗电为 $U_k$：

$$U_B = C_B - C_A - \sum_{k=A+1}^{B-1} U_k$$

若出现 $C_B < C_A$ 或计算出的 $U_B \notin [0, 20]$，算法判定发生电表计数重置，将该点置为 `None`，并重新建立新基准，保证均值计算客观真实。

---

## 🛠️ 快速上手指南

### 1. 克隆仓库与安装依赖

```bash
git clone https://github.com/xbphage/ElecRecord.git
cd ElecRecord

# 安装所需基础依赖
pip install requests SQLAlchemy python-dotenv pytest
```

### 2. 配置环境变量

从示例模板复制生成 `.env` 文件：

```bash
# Windows PowerShell
copy .env.example src/.env
# 或 Linux / macOS
cp .env.example src/.env
```

打开 `src/.env`，填入您的真实抓包参数与 PushPlus Token：

```env
# ============================================================
# 1. 易校园 / 校服宝参数 (微信抓包获得)
# ============================================================
ELEC_AREA_ID=1000000000000001
ELEC_BUILDING_CODE=1496
ELEC_FLOOR_CODE=1002
ELEC_ROOM_CODE=1748

# 微信抓包获取的 Cookie (非常重要)
ELEC_COOKIE=shiroJID=xxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx

# ============================================================
# 2. PushPlus 微信推送配置
# ============================================================
PUSHPLUS_TOKEN=你的PushPlus个人Token
PUSHPLUS_ALERT_TOPIC=2291
ENABLE_PUSH=true

# ============================================================
# 3. 自定义展示与提示文案 (可选)
# ============================================================
ELEC_ROOM_NAME=102层 229室
ELEC_ROOM_TITLE=229
ELEC_RECHARGE_GUIDE=关注「学校后勤公众号」-> 一卡通 -> 缴纳电费
```

### 3. 如何获取抓包参数？

1. **抓取 Cookie 与房间代码**：
   - 手机或 PC 端微信打开「易校园」小程序/公众号 -> 进入“水电缴费” -> 任意查询余额页面；
   - 使用抓包工具（如 Fiddler、Charles、Reqable 或微信开发者工具），过滤 `xiaofubao.com`；
   - 查看请求头中的 `Cookie`，提取 `shiroJID=...`；
   - 查看请求体（Payload），提取 `areaId`、`buildingCode`、`floorCode`、`roomCode`。
2. **获取 PushPlus Token 与配置群组**：
   - 微信搜索关注 **PushPlus (推送加)** 公众号；
   - 登录 [PushPlus 官网](https://www.pushplus.plus/) 获取您的 `Token`；
   - 若需全宿舍共享断电预警，可在 PushPlus 官网创建一个群组（如 `2291`），让室友微信扫码加入，即可全寝同步接收低电告警！

---

## 💻 运行与命令行选项

系统支持多种灵活启动模式：

```bash
# 模式 1: 模拟运行 (Dry-Run)，只拉取数据并计算入库，不实际向微信推送
python src/main.py --dry-run

# 模式 2: 生产运行并强制开启微信推送 (覆盖 .env 中的 ENABLE_PUSH)
python src/main.py --push

# 模式 3: 免打扰模式运行 (不发微信)
python src/main.py --no-push
```

---

## ⏰ 自动化部署（Windows / Linux）

本系统为短平快轻量脚本，推荐使用系统级计划任务每日早晨定时拉起。

### Windows 任务计划程序 (推荐)

1. 按 `Win + R` 输入 `taskschd.msc` 打开“任务计划程序”；
2. 点击右侧“创建基本任务”，命名为 `YiElec_Daily`；
3. **触发器**：选择“每天”，时间设为早晨 **08:30**（此时校方系统通常已完成前一日数据的归档结算）；
4. **操作**：选择“启动程序”：
   - **程序或脚本**：填写您的 Python 解释器绝对路径（例如 `C:\Users\<用户名>\AppData\Local\Programs\Python\Python310\python.exe`）；
   - **添加参数**：填写 `src/main.py --push`；
   - **起始于**：填写项目根目录绝对路径（例如 `D:\Projects\example\ElecRecord`）；
5. 点击“完成”。右键该任务点击“运行”测试，全流程约 2 秒自动退出完成。

### Linux Crontab

```bash
# 每天早晨 08:30 自动执行一次并记录日志
30 8 * * * cd /path/to/ElecRecord && /usr/bin/python3 src/main.py --push >> /var/log/yielec.log 2>&1
```

---

## 🧪 测试验证

本项目配有高仿真的单元测试与端到端模拟测试套件，全面覆盖网络波动、Cookie 过期、服务器累计 Bug、计数器重置、充值断点、停机漏跑补齐与 PushPlus 状态码深层拦截：

```bash
# 运行全套 17 个自动化测试
python -m pytest src/test_usage_fixer.py src/test_full_pipeline.py
```

执行结果：
```text
============================= test session starts =============================
platform win32 -- Python 3.14.7, pytest-9.1.1, pluggy-1.6.0
collected 17 items

src\test_usage_fixer.py ....                                             [ 23%]
src\test_full_pipeline.py .............                                  [100%]

============================= 17 passed in 3.30s ==============================
```

详细测试用例分析与数据回溯请见 [docx/测试报告.md](docx/测试报告.md)。

---

## 📁 目录结构

```text
ElecRecord/
├── .env.example             # 环境变量配置模板 (已脱敏)
├── .gitignore                # Git 规则 (自动隔离 .env 与 dianfei.db)
├── README.md                 # 项目详细说明文档
├── dianfei.db                # 本地 SQLite 持久化数据库 (自动生成)
│
├── src/                      # 核心源码
│   ├── config.py             # 全局配置中心 (优先加载 .env)
│   ├── Model.py              # SQLAlchemy 2.0 ORM 数据模型
│   ├── usage_fixer.py        # 累计 Bug 纠偏纯算法引擎
│   ├── api_client.py         # 网络通信、重试与 PushPlus 封装
│   ├── main.py               # 每日调度流水线入口
│   ├── test_usage_fixer.py   # 算法单元测试套件
│   └── test_full_pipeline.py # 13 场景高仿真全流程端到端测试套件
│
└── docx/                     # 运维交接与技术设计文档
    ├── 项目文档.md           # 详细业务逻辑与表结构设计
    ├── 测试报告.md           # 17 个测试场景与真实验证报告
    ├── 交接文档.md           # Windows 定时任务部署与 FAQ
    └── 设计思路与更新记录.md # 架构演进与版本日志
```

---

## ❓ 常见问题排查 (FAQ)

| 异常现象 | 可能原因 | 解决办法 |
| :--- | :--- | :--- |
| 返回状态码 204 | 易校园 Cookie (shiroJID) 过期 | 重新抓包获取最新 `shiroJID`，填入 `.env` 的 `ELEC_COOKIE` |
| 今日推算日耗电为 `None` | 当天发生了电费充值 (缴费) | 正常现象。充值当天由于余额增加无法算差值，次日将自动由历史接口真实值补齐 |
| 连续几天没开机，数据断档 | 电脑关机或漏跑 | 开机后执行一次 `python src/main.py`，程序会自动把缺失的多天历史一次性批量补齐 |
| PushPlus 报错“服务端验证错误” | Token 填写有误或未激活 | 检查 `.env` 中的 `PUSHPLUS_TOKEN` 是否正确，并确保已在 PushPlus 公众号激活 |
| 日志提示余额不足告警 | 当前剩余电费低于 20 度 | 正常预警提示，请及时登录易校园充值电费 |

---

## 📄 开源许可与免责声明

- 本项目基于 **[MIT License](LICENSE)** 开源。
- **免责声明**：本项目仅供高校学生技术研究与个人宿舍电费预警使用。数据源来自校方公开客户端接口，请勿用于高频爬取、恶意刷接口或商业盈利。因使用不当导致的风控或法律责任由使用者自行承担。
