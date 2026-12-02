# 虚构时区多时区日历（React + TypeScript + FastAPI + PostgreSQL）

跨地区团队安排会议的多时区日历应用。所有时区**完全依据随项目提供的虚构偏移表**
[`tz/offset_table.json`](tz/offset_table.json)，不读取/猜测浏览器时区；事件以
**UTC 整数分钟**与创建时区落库，区间左闭右开、终点严格晚于起点；显示时区切换
只改变投影。支持建日历、创建/拖拽单次会议、日/周视图、冲突提示、区间分栏布局、
零解拒绝与两解显式选择、乐观修订与 operation_id 幂等查询。账号为本地虚构账号，
不接真实邮箱。

内置**应用内提醒中心**：对单次会议设若干非负提前分钟数，提醒身份由
「会议号 + 时间版 + 提前量」组成，到期 UTC = 会议开始 − 提前量；服务端常驻
周期扫描（≤45s）+ 启动恢复补查（关闭期间到期的进错过清单，记录实际发现时刻）；
支持本地安静时段（依虚构偏移表解释为 UTC 禁打扰区间，覆盖不够报「无法确定」）、
已读/稍后/完成分离、改期/取消自动作废旧时间版提醒。**不发送邮件或系统推送，
不承诺应用关闭期间的即时通知。**

---

## 1. 一键启动（Docker Compose，推荐验收方式）

要求：Docker / Docker Compose v2。

```bash
cd <仓库根目录>   # 含 docker-compose.yml 的目录
docker compose up --build
```

启动后：

| 服务 | 地址 | 说明 |
| --- | --- | --- |
| 前端（nginx 静态站 + `/api` 反代） | http://localhost:8080 | 应用入口 |
| 后端 FastAPI | http://localhost:8000 | 健康检查 `/api/health` |
| OpenAPI / Swagger UI | http://localhost:8000/docs | 全栈项目亦自带可运行文档 |
| PostgreSQL 18 | 容器内网 `db:5432` | 数据卷 `ftc_pgdata`；默认**不发布**宿主 5432，避免与本机已有 PG 冲突 |

后端容器入口会等待数据库健康、自动执行**幂等种子**（演示账号 + 题目场景数据），
然后启动 uvicorn。停止：`docker compose down`（加 `-v` 会清空数据卷）。

> 构建源已配置国内镜像：pip 走清华源、npm 走 npmmirror、Maven 不涉及。

---

## 2. 测试账号（本地虚构账号，密码均为 `fictional123`）

| 账号 | 显示名 | 内容 |
| --- | --- | --- |
| `ana` | Ana（跨区组织者） | 2 个日历、16 个种子事件，含全部题目场景（早晚密会组、贯穿长会、重复时刻双实例、跨午夜、跨区对照、今日会议） |
| `bo` | Bo（成员） | 1 个日历、2 个 FIC-GAMMA 事件 |
| `chen` | Chen（成员） | 1 个日历、1 个 FIC-DELTA 事件 |

也可以在登录页切换到「注册本地账号」创建新账号（用户名仅字母数字 `_.\-`，
密码 ≥6 位；注册即自动获得「我的日历」）。

**验收推荐路径**：用 `ana / fictional123` 登录 → 点右上角
「🎯 跳转 2026-01-01 锚点场景」（自动切到日视图 + `FIC-ALPHA` + 展开布局诊断）：

- 时间轴上可见红色斜纹 **不存在时段 03:00–04:00（本地 [180,240)）** 与橙色斜纹
  **重复时段 06:00–07:00（本地 [360,420)）**；
- 06:10–06:40 有两张同钟面的块：`A1 …选「早一次」`（UTC 250–280，偏移 +120）
  与 `A2 …选「晚一次」`（UTC 310–340，偏移 +60），它们在钟面投影上同格、
  被分栏算法分到不同列，互不遮挡；
- 贯穿长会「【贯穿长会】跨地区全天对齐会」UTC [0,1380) 桥接全天，
  当日布局为**单个冲突连通组、组宽 4 列**；早间 6 场、晚间 4 场密会按
  `(起点, 终点, 事件号)` 排序逐项取最小可用列；
- 跨午夜交接会 X1（23:30–次日 00:30）在 01-01 与 01-02 各有一个切片，
  两片指向同一 `uid`，UTC 在第 1380 分钟无缝拼接；
- 拖动任意会议块上下移动：开始时刻改变、**UTC 持续分钟数保持**，
  底部诊断面板记录重排片段与范围；拖动块底边可改结束时间（重新反解并核正时长）；
  若拖拽落点落在 06:00–07:00 重复窗口，同样会弹出「早一次/晚一次」选择框，
  明确选择后才提交（不会静默替你选解）；
- 空白网格按住拖出时间段 → 弹窗；把时间改成 `03:30` 会报「零解不存在」且禁止保存；
  改成 `06:30` 会出现「早一次 / 晚一次」两张候选卡，必须明确选择；
- 编辑弹窗左下角有「删除会议」（带确认与预期修订），删除后该事件所有日切片消失、
  详情接口 404，可对照 `scripts/verify_scenarios.py` 的删桥接长会一致性检查。

**提醒中心验收路径**（用 `ana / fictional123` 登录）：

- 打开任意会议编辑弹窗 → 「提醒」区输入 `10` 点「添加」（可多条，0=会议开始时）
  → 「保存提醒设置」；到期 UTC = 会议开始 − 提前量，逐条列出（含安静延后/无法确定标注）；
- 点顶栏 🔔 打开提醒中心：五个页签（待办 / 错过 / 即将到期 / 已作废 / 已完成），
  顶部可设本地安静时段（如 FIC-ALPHA 22:00–07:00，依偏移表解释为 UTC 禁打扰区间）；
- 对待办可「标为已读」（已读≠完成）、「稍后 10 分钟」（产生带父提醒身份的新到期记录）、
  「完成」（完成历史在改期/取消后仍保留）；
- 把设有提醒的会议**拖动改期**：旧时间版提醒（含已发现待办）全部作废进「已作废」，
  并按原提前量在新时间版重新登记（见「即将到期」）；删除会议同理作废但不重登记；
- 提醒到期由服务端常驻扫描发现（周期 ≤45 秒，运行中最多 60 秒）；关闭后端再启动，
  关闭期间到期的提醒会在启动恢复时进入「错过」页签，并标注**实际发现时刻**；
- 提前量锚定会议开始时刻落库，刷新页面/重开应用不会改变提前量。

---

## 3. 本地开发启动（本工作区已实际执行的方式）

容器内预装运行时：Python 3.12.10（`/opt/python-3.12/bin/python3`）、
Node 22.14 / npm 10.9.2（`/opt/node-22/bin/node`、`/opt/node-22/bin/npm`）、
PostgreSQL 18（`127.0.0.1:5432`，库/用户/密码均为 `ccdev`，库 `ccdev` 已存在）。

### 3.1 后端（FastAPI + SQLAlchemy + PostgreSQL）

```bash
cd backend           # 仓库根目录下

# 首次：创建项目专用 venv 并安装依赖（仓库内已建好 .venv 且依赖已装，可跳过）
/opt/python-3.12/bin/python3 -m venv ../.venv
../.venv/bin/pip install -r requirements.txt

# 初始化表结构并写入幂等种子（对 ccdev 库）
../.venv/bin/python -m app.seed
# 如需重建演示账号数据：../.venv/bin/python -m app.seed --reset

# 启动 API（http://127.0.0.1:8000，文档 /docs）
../.venv/bin/uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

可用环境变量覆盖：`DATABASE_URL`（默认
`postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev`）、
`TZ_TABLE_PATH`（默认自动定位仓库根 `tz/offset_table.json`）、`CORS_ORIGINS`、
`REMINDER_SCAN_SECONDS`（提醒常驻扫描周期，默认 45，硬上限 45 秒）。

### 3.2 前端（React 18 + TypeScript + Vite）

```bash
cd frontend          # 仓库根目录下

# 安装依赖（node_modules 已安装；若 npm 缓存目录 /home/node/.npm 因属主问题报 EACCES，
# 改用可写缓存：npm_config_cache=/tmp/npm-cache npm install）
/opt/node-22/bin/npm install

# 开发服务器 http://127.0.0.1:5173 ，/api 自动代理到 127.0.0.1:8000
/opt/node-22/bin/npm run dev

# 类型检查 + 生产构建（产物 frontend/dist）
/opt/node-22/bin/npm run build
```

生产形态也可用任意静态服务器托管 `frontend/dist`，并把 `/api` 反代到后端
（容器镜像已内置 nginx 配置 `frontend/nginx.conf`）。

---

## 4. 验证方式与实际执行结论

> 以下命令均在本容器内**实际运行过**，结论为真实输出；完整逐项报告见
> [`VERIFICATION_REPORT.md`](VERIFICATION_REPORT.md)（由脚本生成）。

### 4.1 后端自动化测试（52 项全部通过）

```bash
cd backend           # 仓库根目录下
DATABASE_URL=postgresql+psycopg://ccdev:ccdev@127.0.0.1:5432/ccdev_test \
  ../.venv/bin/python -m pytest tests/ -q
# 结果：52 passed
```

`tests/` 覆盖：偏移表两个锚点的精确反解（`[180,240)` 零解、
`[360,420)` 两解 UTC 270/330）、覆盖范围外不回退、跨午夜切片 UTC↔本地一致性、
布局排序/最小可用列/半开边界/组宽/删桥拆组/拖动重排、API 全流程
（注册登录、零解 422、两解 409+候选、修订冲突 409 不覆盖、operation_id
幂等回放与按号查询、拖动保时长、跨午夜两片、切时区投影不变、冲突不拒绝、
跨账号隔离）、种子场景与删除桥接长会一致性，以及**提醒中心 23 项**
（登记身份与幂等替换、验收场景「10:00 提前 10 分、09:49 改 11:00、10:40 关闭、
11:10 恢复进错过清单」、改期作废已完成保留、取消与旧任务回包拦截、
时间版只在改时间时 +1、发现只生成一次、8 并发两标签原子登记、时间回退不重放、
错过只在恢复补查时标记、安静时段延后/无法确定、已读/稍后/完成分离、
稍后落安静区同规则延后、稍后记录随改期作废、提醒中心逐条一致、
删除日历级联作废提醒、API 全流程与鉴权）。测试使用独立库 `ccdev_test`，
每用例清表。

### 4.2 前端核心逻辑测试与构建（18 项全部通过）

```bash
cd frontend          # 仓库根目录下
./node_modules/.bin/vitest run      # 结果：Test Files 3 passed，Tests 18 passed
./node_modules/.bin/tsc --noEmit    # 结果：0 error
./node_modules/.bin/vite build      # 结果：built，dist 产出 index.html + assets
```

TS 引擎是 Python 引擎的同语义镜像，测试直接读取仓库根同一份
`tz/offset_table.json`，钉住锚点事实与布局拓扑；布局测试额外断言
「同一连通组内每条片段的渲染列分母 `cols` 必须等于组宽」并模拟渲染矩形
校验垂直交叠片段水平不重叠（回归曾出现先处理片段用未定型列数导致长会
全宽覆盖、A1/A2 重叠的问题）。提醒工具函数测试钉住提前量解析（非负整数）、
集合规整、安静时段边界校验与标签格式化。

### 4.3 端到端场景脚本（对运行中的真实服务发 HTTP，37 项全部通过）

先按 3.1 启动后端并确保已 `python -m app.seed`，然后：

```bash
cd <仓库根目录>
.venv/bin/python scripts/verify_scenarios.py
# 结果：SUMMARY: 37 passed, 0 failed；报告写入 VERIFICATION_REPORT.md
# 对 Docker/nginx 验收：BASE_URL=http://localhost:8080 .venv/bin/python scripts/verify_scenarios.py
```

脚本实测：锚点反解接口数值；种子日 13 切片/单组宽 4/零遮挡；A1/A2 保存的
实际 UTC；跨午夜两片在 1380 拼接；Alpha/Beta 投影差异而 UTC 不变；
临时拓扑上拖动 +60 分钟时长保持、拖动改结束后时长核正（60→105）、
逐列校验无遮挡并记录重排键；零解 422、两解 409 带候选、选早/晚写入 270/330；
预期修订匹配成功、旧修订 409 且标题不被覆盖；operation_id 重试回放同一 uid、
`GET /api/operations/{id}` 可查首次结果、同号不同载荷 409；删除桥接长会后
404、分组由 2 拆为 3 且零遮挡、剩余分片 UTC 全部落在事件记录内、跨午夜两片
一致；临时日历级联清理（跑完库内仍为 3 用户/4 日历/19 种子事件）。

### 4.4 提醒中心虚拟时钟驱动（27 项全部通过）

```bash
cd <仓库根目录>
.venv/bin/python scripts/reminder_driver.py
# 结果：SUMMARY: 27 passed, 0 failed；报告写入 VERIFICATION_REMINDERS.md
```

驱动用**虚拟时钟**（5 秒步长，可模拟关闭/恢复/回拨）在独立测试库上对照两种
调度策略，实测结论（本次运行）：**持久到期任务路** 72 条到期平均/最大发现延迟
0.0s/0.0s、索引查询 1 次（启动重建）；**周期扫描路（45s）** 72 条平均/最大
10.0s/15.0s、索引查询 1066 次；两路均满足运行中最多 60 秒发现、单次
「查找+登记」模拟耗时 ≤10 秒（实测最大 0.39s）。场景覆盖：验收场景
（09:49 改期后 09:50 不提醒；10:40 关闭、11:10 恢复，10:50 到期进错过清单，
实际发现时刻 11:10）、旧任务回包核时间版拦截、安静时段延后与恢复 60 秒保证、
覆盖不够报无法确定、稍后带父身份、8 并发原子登记（仅 1 条待办）、
时间回退不重放、改期后提醒中心逐条一致、重开后提前量不重置。

### 4.5 提醒中心 HTTP 端到端（32 项全部通过）

先按 3.1 启动后端，然后：

```bash
cd <仓库根目录>
.venv/bin/python scripts/verify_reminders.py
# 结果：SUMMARY: 32 passed, 0 failed；结果追加到 VERIFICATION_REMINDERS.md
# 对 Docker/nginx 验收：BASE_URL=http://localhost:8080 .venv/bin/python scripts/verify_reminders.py
```

实测：登记身份与幂等替换、负提前量 422、发现只生成一次、已读≠完成、
稍后产生带父身份的新到期记录（完成态不能再稍后 409）、安静时段起止相同 422、
未来安静窗口内到期不生成待办（即将到期中标注延后至下一非安静分钟）、
过去安静到期补查发现时标明原到期与延后原因、改期时间版 +1 且旧版作废/新版
按提前量重登记、取消会议全部作废而完成历史保留、调度器统计（周期 ≤45s、
保证 60s）、未登录 401。

### 4.6 浏览器交互说明

本容器内没有可用的无头浏览器，因此**未执行真实鼠标点击的浏览器自动化**；
UI 的正确性由 `tsc` 严格类型检查、生产构建、Vite dev 服务与 `/api` 代理冒烟、
前后端同构的引擎/布局单测（12 项，含「组内 cols 必须统一为组宽、渲染矩形
两两不重叠」回归）、用真实服务网格数据驱动前端布局的一次性探针（结果与后端
Python 报告逐键一致：L=0/4、A1=1/4、A2=2/4）以及 37 项 HTTP E2E 共同保证。
独立代码审查曾发现前端布局镜像在组宽定型前写入 `cols` 导致长会全宽覆盖、
A1/A2 重叠的 P0 缺陷，已修复并由上述回归测试与探针锁定。建议验收方按第 2 节
路径在浏览器中手工拖拽确认（交互代码位于
`frontend/src/components/DayColumn.tsx`、`EventModal.tsx`、
`AmbiguousChoiceDialog.tsx`）。

---

## 5. 时区与布局模型（题目要点的实现位置）

- **唯一偏移表**：[`tz/offset_table.json`](tz/offset_table.json)。坐标为自
  `epoch_utc=2026-01-01T00:00Z` 起算的 UTC 整数分钟；段为左闭右开
  `[start_utc_min, end_utc_min)`，`offset_min` 为整数分钟偏移；
  本地墙钟坐标 `local = utc + offset`。
  - `FIC-ALPHA`：`[-720,120) +60`、`[120,300) +120`（UTC 120 跳变，
    本地 `[180,240)` 空缺）、`[300,1058400) +60`（UTC 300 回拨，
    本地 `[360,420)` 重复，390 → UTC 270/+120 与 330/+60）。
  - 另有 `FIC-BETA`（+420 恒定）、`FIC-GAMMA`（-300 恒定）、
    `FIC-DELTA`（600/1200 双跳变）。覆盖范围外抛 `OutOfCoverage`，
    前后端均不回退浏览器时区。
- **反解语义**（`backend/app/tzengine.py` 与 `frontend/src/core/tz.ts` 同构）：
  对每个偏移段求墙钟区间包含关系；0 解 → `422 LOCAL_TIME_NONEXISTENT`；
  2 解且未选择 → `409 LOCAL_TIME_AMBIGUOUS` 并返回候选；
  前端弹窗提供「早一次/晚一次」显式选择，保存所选实际 UTC。
- **存储**：`events` 表保存 `uid`（唯一身份）、数值 `id`（事件号）、
  `start_utc_min/end_utc_min/duration_min`（BigInteger 整数分钟，
  CHECK 由服务层保证 end>start）、`created_zone_id`、`revision`。
- **切片**：`slice_event_to_day` 按显示区本地日界把事件投影拆分；
  跨午夜产生多日切片、同一 `uid`；每个几何片段的 UTC 端点随墙钟裁剪严格反推，
  保证 `local - utc = offset` 一致；回拨导致同一日内两段投影保留在同一
  slice 的 `geometry` 中。`GET /api/calendar/grid?zone_id=&start_date=&days=`
  返回每日 `slices`、异常带 `anomalies`、服务端布局报告与 UTC 冲突对。
- **分栏布局**（`backend/app/layout.py` / `frontend/src/core/layout.ts`）：
  半开交叠 `a.start < b.end && b.start < a.end`（end==next.start 不交叠）；
  交叠图并查集得到冲突连通组；组内按 `(start, end, event_no, key)` 排序，
  逐项取最小可用列（某列末段终点 ≤ 当前起点即可复用）；组列宽 = 贪心列数
  = 最大同时占用；`validate_layout_no_occlusion` 校验同列不遮挡与列数一致；
  `relayout_diff` 记录拖动/删桥前后列、组与几何变化。前端采用
  「每日全算、拖动后整日重排」路线（题目允许），诊断面板展示分组与重排范围。
- **冲突提示**：创建/编辑/移动响应返回 `conflicts`，网格用 UTC 真实交叠对
  标记红色冲突块；冲突不拒绝保存。
- **并发与幂等**：写请求可带 `operation_id`（或 `X-Operation-Id` 头）；
  `operations` 表记录请求哈希与首次响应，同号同载荷回放、同号异载荷 409；
  响应未知时 `GET /api/operations/{operation_id}` 查询。编辑携带
  `expected_revision`，不匹配返回 `409 REVISION_CONFLICT` 与当前事件，
  不覆盖旧数据；前端弹窗据此提示并加载最新版本。

## 5.1 提醒中心模型（本题要点的实现位置）

- **身份与到期**：`reminder_rules` 唯一约束 `(event_uid, time_version, advance_min)`
  即「会议号 + 时间版 + 提前量」；`due_utc_min = start_utc_min − advance_min`，
  提前量锚定会议开始落库，与页面刷新时间无关。`Event.time_version` 仅在实际
  起止时刻改变时 +1（改标题不 bump）。
- **到期记录与待办**：`reminder_dues`（initial 随登记创建；snooze 由稍后产生，
  带父提醒身份 rule_id + parent_todo_id，唯一约束 `(rule_id, kind, due_utc_min)`）；
  发现时原子翻转 `status`（`UPDATE ... WHERE status='pending'`，SAVEPOINT 保护）
  并插入 `reminder_todos`（`due_id` 唯一）——**发现只生成一次待办**，两标签/
  两进程并发补查也只落一条。
- **改期/取消**：改期（时间版 +1）使旧时间版全部未完成产物作废——未发现的到期
  记录与已发现未完成待办（含稍后产生的记录），完成历史保留；并按旧提前量集合在
  新时间版重登记。取消会议（含删除日历级联）全部作废不重登记。持久任务的旧回调
  核 `time_version` 与状态，**旧任务回包不得重建待办**。
- **两种调度策略**（`backend/app/reminder_schedulers.py`，驱动对照实测）：
  持久到期任务路为每条到期记录维护持久任务（库记录为持久形态，内存定时器随库
  重建，改期/取消即失效），运行中最接近到期时刻；周期扫描路统一周期
  （≤45 秒）查询待提醒时间索引，常驻任务少、发现延迟至多一个扫描周期。
  两路均保证运行中最多 60 秒发现；运行时采用周期扫描
  （`REMINDER_SCAN_SECONDS`，默认 45，超 45 钳制），启动时先恢复补查。
- **恢复补查（错过清单）**：应用启动/恢复立即扫描已到期且未登记者，按到期先后
  生成待办并标 `missed=true` 进错过清单，`discovered_at_min` 为**实际发现时刻**
  （不伪造准时）；运行中发现的项不标错过。
- **安静时段**：每用户一条本地时段设置（支持跨午夜），用 `offset_at` 把 UTC 分钟
  映射为本地当日分钟判定禁打扰；到期落其中则在**下一已确认非安静分钟**才生成
  待办（前向逐分钟扫描，上限 31 天），待办标明原到期与延后原因；偏移表覆盖不够
  （到期本身或前向扫描越界）报「无法确定」而不猜——按到期发现并标注
  `quiet_status=undetermined`。60 秒发现保证仅适用于非安静时段内待发现项，
  安静结束恢复同一保证。
- **状态机**：`unread → read →（done）`，`unread/read → snoozed →（done）`；
  已读、稍后、完成三者分开——已读不等于完成；稍后产生带父提醒身份的新到期
  记录（落安静区按同规则延后）；作废（`invalidated`）由改期/取消/移除触发，
  完成（`done`）历史永久保留。时间回退不会让已处理记录再出现（只按状态与
  唯一约束驱动，不回看时钟）。

## 6. 主要 API（OpenAPI：http://localhost:8000/docs）

`POST /api/auth/register|login`、`GET /api/auth/me`、`POST /api/auth/logout`；
`GET/POST /api/calendars`、`PATCH/DELETE /api/calendars/{id}`；
`GET /api/tz/table`、`GET /api/tz/zones`、`POST /api/tz/resolve-local`、
`GET /api/tz/utc-to-local`；
`GET /api/events`、`GET/POST /api/events`、`PATCH /api/events/{uid}`、
`POST /api/events/{uid}/move`、`DELETE /api/events/{uid}`；
`GET /api/calendar/grid`、`GET /api/calendar/day-layout`；
`GET /api/operations/{operation_id}`；`GET /api/health`。

提醒中心：`GET/PUT /api/events/{uid}/reminders`（按当前时间版查询/替换提前量集合）、
`GET /api/reminder-center`（待办/错过/即将到期/已作废/已完成，逐条附会议详情）、
`GET /api/reminder-center/summary`（未读角标）、
`POST /api/reminder-todos/{id}/read|snooze|done`（已读/稍后/完成分离）、
`GET/PUT /api/reminder-settings/quiet-hours`（本地安静时段）、
`POST /api/reminders/discover`（手动触发一次扫描，便于验收）、
`GET /api/reminders/scheduler`（调度器统计）。
除注册/登录/健康检查外均需 `Authorization: Bearer <token>`。

## 7. 目录结构

```
133/
├── docker-compose.yml          # db + backend + frontend 一键编排
├── .dockerignore
├── tz/offset_table.json        # 唯一虚构偏移表（前后端共用的事实源）
├── scripts/verify_scenarios.py # 37 项端到端场景验证，产出 VERIFICATION_REPORT.md
├── scripts/reminder_driver.py  # 提醒虚拟时钟驱动（27 项，两调度路对照）
├── scripts/verify_reminders.py # 提醒中心 HTTP 端到端（32 项）
├── VERIFICATION_REPORT.md      # 最近一次实际验证报告（日历场景）
├── VERIFICATION_REMINDERS.md   # 最近一次提醒驱动 + E2E 验证报告
├── backend/
│   ├── Dockerfile  entrypoint.sh  requirements.txt
│   ├── tests/                  # pytest 52 项（引擎/布局/API/种子场景/提醒中心）
│   └── app/
│       ├── main.py config.py database.py models.py schemas.py
│       ├── security.py deps.py operations.py errors.py clock.py
│       ├── tzengine.py         # 时区引擎（权威）
│       ├── layout.py           # 分组分栏与重排差异
│       ├── calendar_service.py # 领域服务/切片/冲突（改期/取消挂钩提醒作废）
│       ├── reminders.py        # 提醒中心领域服务（登记/发现/安静时段/稍后/作废）
│       ├── reminder_schedulers.py # 两种调度策略（持久任务/周期扫描，驱动对照）
│       ├── reminder_runtime.py # 运行时：启动恢复补查 + ≤45s 常驻扫描
│       ├── seed.py             # 幂等种子（--reset 重建演示账号）
│       └── routers/            # auth/calendars/tz/events/calendar_view/operations/reminders
└── frontend/
    ├── Dockerfile nginx.conf .dockerignore package.json vite.config.ts vitest.config.ts
    └── src/
        ├── main.tsx App.tsx styles.css
        ├── api/client.ts
        ├── core/tz.ts layout.ts        # 与 Python 同构的引擎/布局
        ├── core/reminderUtils.ts       # 提醒纯函数（解析/标签）
        ├── core/*.test.ts              # vitest 18 项
        ├── calendar/viewUtils.ts
        ├── utils/date.ts
        └── components/                  # Login/TopBar/Sidebar/CalendarGrid/DayColumn/EventBlock/EventModal/Diagnostics/ReminderCenter
```
