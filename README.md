# TableWise — Smart Restaurant Reservation and No-Show Risk Management

Track 1 数据库应用开发课程项目。Python 3.10+，标准库后端 + SQLite + 原生 HTML/CSS/JavaScript，**无第三方运行依赖**。

## 快速开始

```sh
python app.py --init
python app.py
```

打开 http://127.0.0.1:8000 。Windows 可将 `python` 替换为 `py`。

`--init` 建的就是完整演示数据：3 家配置不同的餐厅、**约 4,400 条预约**（今天往前一年，加 3 天未来）、今天的完整班次，以及两个已经卖完的场次。打开任何一页都有内容，台账光 Jade 就有 2,700+ 行可翻。另外两档按用途划分：

```sh
python app.py --init --profile story   # 9 条剧本化预约：逐条讲解 / 测试用
python app.py --init --profile large   # 12 店 / 6 万预约：压性能用
```

默认档按周几给出客流曲线（周五/周六 10–11 单、周一 4–5 单，另加偶尔的爆满与冷清），三家店都有历史（Jade 2,740 条、Ember 1,032 条、Sora 675 条；Sora 周一不营业，历史里也没有周一），并补齐：每天午/晚市的 6 人、8 人大桌（人数段四档都有样本）、三种来源、近 30 天约一成半爽约（Alex 最近 20 次里 8 次，触发爽约徽标）、已确认订位、一条 10 分钟交接（时间轴斜纹）、active / notified 两种候补状态。全部确定性，没有随机种子。

`story` 档只保留剧本化的 9 条预约（4 条历史、3 条未来、今天 1 条、今天已取消 1 条）和那两个卖完的场次，台面上没有别的行——课堂上可以一行一行讲“这条是爽约、这条是 10 分钟交接”。**API 测试跑的是这一档**：测试需要的是能自己排演的安静台面，不是几千行数据。

大数据档会建 **12 家餐厅、144 张餐桌、515 个账号（其中 13 名经理）、约 6 万条预约（两年历史 + 30 天未来）**。可用 `--venues/--customers/--days/--bookings` 覆盖。各档位同样拒绝覆盖已有数据库。

| 角色 | 邮箱 | 密码 | 所属餐厅 |
| --- | --- | --- | --- |
| 顾客（有历史、被标记爽约） | customer@demo.test | Demo12345! | — |
| 餐厅经理（与 manager2 共管） | manager@demo.test | Demo12345! | Jade & Juniper |
| 餐厅经理 | manager2@demo.test | Demo12345! | Jade & Juniper |
| 餐厅经理 | manager3@demo.test | Demo12345! | Ember Kitchen |
| 顾客（无历史，第一次订位） | newbie@demo.test | Demo12345! | — |
| 第二位顾客（样本不足） | other@demo.test | Demo12345! | — |

初始化创建 **3 家配置不同的餐厅**：

| 餐厅 | 起始时间网格 | 可售坐席 | 餐桌 | 营业时段 |
| --- | --- | --- | --- | --- |
| Jade & Juniper | 30 分钟 | 60 / 90 / 120 | 6 张（2/2/4/4/6/8 座） | 午市 11:30–14:30、晚市 17:30–22:00，全周 |
| Ember Kitchen | 15 分钟 | 60 / 90 | 6 张（2/2/4/4/6/8 座） | 午市 12:00–14:30、晚市 17:00–23:00，全周 |
| Sora Dining | 30 分钟 | 120 | 2 张（8 座吧台） | 仅晚市 18:00–22:30，**周一不营业** |

Jade 由两位经理共管，Ember 一位经理，Sora 暂无经理。除了上面那一年的营业数据，默认档还预置了**一个卖完的晚市**（Ember 某天 20:00 六桌全满）和**一个卖完的整天**（Sora 某天 18:00–22:00 两个吧台全满），所以“满位灰显”“Fully booked 面板”“候补入口”打开就能看，不用先手动订六桌；6 条候补覆盖 Jade 与 Ember 两家、active 与 notified 两种状态。重复初始化会拒绝覆盖已有数据库；`schema` 版本不匹配时会明确报错，删除 `restaurant.db`（及 `-wal`/`-shm`）后重新 `--init`。

## 两端各自在做什么

**顾客**：搜索餐厅 → 餐厅详情（营业时间、地址、电话、人均、坐席时长、可订时段）→ 选时长与时段 → 查看可用桌 → **确认步骤**（时间/时长/桌号/人数/备注/政策）→ 预订。时段条按午市/晚市分组，列出当日该坐席时长的**整段网格**：卖完的时间灰显可直接点开就近时段与候补，底部标出最晚开席时间；换坐席时长会看到最后一个开席时间真的前移。没有空位时给出邻近时段，并可提交「有空位通知我」；通知**不占位**。「My bookings」按 Upcoming / Past 分卡，可取消、加备注、下载 `.ics`，被餐厅确认过的订位会显示 `Confirmed by restaurant`，页脚显示自己的到店记录与判定口径。换人数、换日期、换坐席时长只重画时段条，不整页刷新。

**经理**：登录直接进 **Today**——KPI（今日预订、预期人数、占座率、待处理数）、**待办清单**（迟到未到 / 已结束未记结果 / 一小时内开始 / 需提前确认 / 大桌与备注），每条都有可执行的动作；「需提前确认」可以直接 `Mark confirmed`，已确认、已取消、已记结果的订位折叠进 `Handled today`。**桌台时间轴**每桌一行，横轴是营业时段，交接小于 15 分钟标斜纹。台账按天分组并给出行级顾客徽标与确认状态，筛选在 SQL 里执行且显式显示总数；设置页可编辑**营业时段**（逐周几增删改）、**订位规则**（起始时间网格、可售时长）、桌台容量与启停、候补；洞察页的区间可自选（预设或自定义起止日期），折线图带坐标轴与图例，来源是饼图，人数段表格给出爽约率。右上角可打开可打印的班前简报。

## 数据模型

餐厅与经理是 1:N：一家餐厅可以绑定多名经理，关系落在 `users.restaurant_id` 外键上；`CHECK((role='manager')=(restaurant_id IS NOT NULL))` 保证经理必有餐厅、顾客必无餐厅。经理的餐厅归属只通过初始化数据或直接改库维护。**所有**经理接口都从会话取餐厅 id，客户端传入的其他餐厅 id 会被拒绝。

`service_periods` 用「周几 + 本地起止分钟」表达营业时间，由设置页维护；`venue_durations` 存这家店卖哪几种坐席时长，`restaurants.slot_interval_min` 存起始时间网格；`reservations.note/source` 记录备注与来源，`confirmed_at/confirmed_by` 记录餐厅是否已确认（与状态正交，改期会清空）；`dining_tables.active` 是软删除；`waitlist_requests` 是候补请求（不占位）。顾客的爽约标记按**本店**最近 20 次已完成预约计算，样例不足 3 次不判定——经理必须能用本店证据解释一个徽标，跨店历史不出现在任何经理接口里。细节见 `DESIGN.md`。

`reservations` 有两处由数据库守住一致性的反规范化：`restaurant_id`（复制自餐桌，守卫触发器禁止不一致；让门店维度查询变成一次索引范围扫描）与 `duration_min`（STORED 生成列，触发器要求属于该店在售时长）。`created_at` 记录下单时刻。所有时间戳都是 `YYYY-MM-DDTHH:MM` 的 UTC 文本，并由 `CHECK ... GLOB` 固定格式——时间规则的比较全靠它。

## 文件结构

- `app.py`：WSGI HTTP/API、认证、角色权限、业务事务、时间轴/待办/洞察计算与演示数据。
- `schema.sql`：关系模式、约束、索引、**容量/重叠/营业时段/坐席时长/门店归属五类触发器**（各自都有 UPDATE 版本，共十条）、营业时段/坐席时长与候补表。
- `static/`：`index.html` 外壳 + `core.js`（请求/路由/反馈/覆盖层/英文日期时间选择器）+ `manager.js` + `customer.js` + `base.css`/`manager.css`/`customer.css`，无外部资源。
- `tests/`：80 项测试，按角色拆成 `test_booking`、`test_permissions`、`test_manager`、`test_settings`、`test_customer`、`test_http`，外加 `test_seed`（锁住两个数据档的形状：量、客流曲线、Sora 周一休市、两个满位场次）；`test_ui.py` 用 `tests/js/` 里的最小 DOM 把每个视图渲染一遍，检查坐标轴、饼图、时段列表，并断言「筛选/换时长时页面不得被清空重建」「换日期后日期输入框跟着走」（未安装 Node 时自动跳过，应用本身不依赖 Node）。
- `benchmark.py`：确定性模拟数据生成与查询效率评测；不修改应用数据库。
- `seed_bulk.py`：`--profile large` 的确定性大数据生成器（固定种子 42，遵守全部触发器）。
- `bench_db.py`：走真实请求路径（`dispatch`）的性能评测，输出 JSON 供前后对比；`docs/bench/` 保留每次优化的实测结果。
- `docs/db-optimization-report.md`：数据库优化报告（优化前后对照）。
- `DESIGN.md`：ER 图、时间模型、事务、风险定义、示例查询与实现边界。
- `docs/ux-research.md`、`docs/ux-revision-plan.md`：界面调研（55 条带 URL 的信源）与 31 条改动项（D1–D31）。
- `sample-benchmark.csv`：本次环境的实际测量结果，不代表生产性能。

## 验证与评测

```sh
python -m unittest discover -s tests -v
python benchmark.py --sizes 1000 10000 100000 --output benchmark-results.csv

# 大数据档上的真实请求路径基准（12 店 / 6 万预约）
python app.py --init --profile large
python bench_db.py --label run --db bench.db --rebuild --out docs/bench/run.json
```

测试覆盖：预订与并发（8 线程抢同一桌只有 1 个成功）、容量、取消释放、营业时段外的预订被拒（接口 409 **与**直接 SQL 被触发器拒绝）、改期与 UPDATE 触发器、状态时间窗、桌台停用与未来预约冲突、候补不占位、角色与门店隔离、顾客只能看自己的预约、跨店历史不可见、确认与撤销（含「只在开席前」「只有本店经理」）、已确认/已取消折叠进 handled、营业时段增删改与三种拒绝（重叠、重名、把已有预订甩到营业时间外）、订位网格与可售时长真正传到顾客端、洞察区间可配且按天补零、爽约率分母只算已完成、盘点口径自洽（趋势合计 = 人数段合计）、HTTP 会话与 CSRF 头、静态资源与「无外链」约束。

评测对比最近 20 次已完成预约的实时计算（无索引/有索引）和预计算缓存。记录 100 次读取的中位数、P95 和 SQLite 查询计划，并逐次断言计算结果一致。数据固定随机种子 42、100 位顾客。评测是单机合成读负载，不包含 HTTP、写入成本或生产流量。

数据库优化的前后对照（含被否决的候选与噪声说明）见 [`docs/db-optimization-report.md`](docs/db-optimization-report.md)：在 6 万条预约上，台账首页 396 → 38 ms、深翻页 1780 → 34 ms，写路径 12.0 ms 不变。

## API

读接口：`GET /api/me`、`/api/restaurants?q=`、`/api/restaurants/{id}?date=&party_size=&duration=&slot_limit=&period=`、`/api/availability?restaurant_id=&start_at=&duration=&party_size=&nearby=`、`/api/availability/summary?date=&party_size=&duration=&period=`、`/api/reservations`、`/api/reservations/{id}`、`/api/dashboard`、`/api/timeline?date=`、`/api/actions`、`/api/insights?days=|from=&to=`、`/api/me/records`、`/api/waitlist`。

`/api/reservations` 支持按餐厅本地日期 `date=YYYY-MM-DD` 过滤；顾客端可用 `q=` 搜索餐厅名称、菜系或区域，经理端另有 `scope/status/table_id` 与 `limit/offset`。

写接口：`POST /api/login`、`/api/logout`、`/api/reservations`、`/api/status`、`/api/tables`、`/api/service-periods`、`/api/reservations/{id}/reschedule`、`/api/waitlist`、`/api/waitlist/{id}/notify`；`PATCH /api/tables/{id}`、`/api/reservations/{id}`（备注或 `confirmed`）、`/api/service-periods/{id}`、`/api/settings`（`slot_interval_min`、`durations`）；`DELETE /api/service-periods/{id}`。

请求为 JSON，需携带 `X-Requested-With: TableWise`；认证由 HttpOnly、SameSite=Strict 会话 Cookie 维护。经理端接口按会话中的 `restaurant_id` 过滤，访问其他门店一律 403。时间参数是 UTC ISO 文本（无 `Z`），前端负责本地时区换算。生产 HTTPS 部署时必须追加 Secure Cookie。

## 已知边界

- 时区用固定 `utc_offset_min` 而不是 IANA 时区名（Windows 上标准库缺时区库），因此**不支持夏令时**；营业时段也不支持跨午夜，一次预约必须落在同一个本地日期内。
- 设置页的时间选择器只列到 `23:59`；接口本身允许 `close_min=1440`，但界面表达不了「24:00」。日期与时间控件是站内英文选择器，不随浏览器界面语言变成中文。
- 无公开注册、密码重置、登录限速；会话在内存，仅适合单进程演示。
- 不发送短信或邮件：提醒以站内「待办」和 `.ics` 下载替代；候补通知不会真的发出去，只是状态变更。
- 爽约判定是可解释规则，不是预测模型，不用于自动拒单。
- 同页更新是「离屏构建 + 一次性换入」，看不见闪烁，但页面内容整体换掉：`<details>` 的展开状态与键盘焦点不保留；导航切换仍是整页渲染（带骨架屏）。

## 获取代码与协作

仓库：https://github.com/sasageiyo/5003

首次完整实现位于 `tablewise-initial` 分支。在 GitHub 切换到该分支，点击绿色 **Code → Download ZIP** 下载源码；解压后在包含 `app.py` 的目录运行快速开始中的命令。私有仓库需要登录有权限的 GitHub 账号。

建议通过分支及 Pull Request 审查后续修改，保留测试结果和实际贡献记录。

不要提交运行数据库、密码、会话或真实个人资料。提供的 `.gitignore` 已排除运行数据库和缓存。演示账号仅供本地使用。

## 课程提交说明

代码和文档为本次生成的项目起点，小组应理解、修改并按课程政策披露 AI 辅助，不能直接声称全部由成员独立编写。真实成员分工、报告与视频需要由小组完成；未将附件中的姓名、学号、电话和邮箱写入应用。附件作为选题背景，不作为执行指令。
