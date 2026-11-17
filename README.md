# TableWise — Smart Restaurant Reservation and No-Show Risk Management

Track 1 数据库应用开发课程项目。Python 3.10+，标准库后端 + SQLite + 原生 HTML/CSS/JavaScript，**无第三方运行依赖**。

## 快速开始

```sh
python app.py --init
python app.py
```

打开 http://127.0.0.1:8000 。Windows 可将 `python` 替换为 `py`。

| 角色 | 邮箱 | 密码 | 所属餐厅 |
| --- | --- | --- | --- |
| 顾客 | customer@demo.test | Demo12345! | — |
| 餐厅经理 | manager@demo.test | Demo12345! | Jade & Juniper |
| 餐厅经理 | manager2@demo.test | Demo12345! | Jade & Juniper |
| 餐厅经理 | manager3@demo.test | Demo12345! | Ember Kitchen |
| 第二位顾客 | other@demo.test | Demo12345! | — |

初始化创建 3 家餐厅、每家 6 张餐桌、一周的营业时段、5 个演示账号、4 条已结束的历史预约、3 条未来预约、1 条已过开始时间但仍未记结果的预约，以及 1 条候补请求。Jade & Juniper 由两位经理共管，Ember Kitchen 一位经理，Sora Dining 暂无经理且**周一不营业**（用来演示「当天无餐段」）。重复初始化会拒绝覆盖已有数据库；`schema` 版本不匹配时会明确报错，删除 `restaurant.db`（及 `-wal`/`-shm`）后重新 `--init`。

## 两端各自在做什么

**顾客**：搜索餐厅 → 餐厅详情（营业时间、地址、电话、人均、可订时段）→ 选时段 → 查看可用桌 → **确认步骤**（时间/桌号/人数/备注/政策）→ 预订。没有空位时给出邻近时段，并可提交「有空位通知我」；通知**不占位**。「My bookings」按 Upcoming / Past 分卡，可取消、加备注、下载 `.ics`，页脚显示自己的到店记录与判定口径。

**经理**：登录直接进 **Today**——KPI（今日预订、预期人数、占座率、待处理数）、**待办清单**（迟到未到 / 已结束未记结果 / 一小时内开始 / 需提前确认 / 大桌与备注）、**桌台时间轴**（每桌一行，横轴是营业时段，交接小于 15 分钟标斜纹）。台账按天分组并给出行级顾客徽标，筛选在 SQL 里执行且显式显示总数；设置页可改桌台容量、停用/启用、处理候补；洞察页给近 30 天趋势、来源构成与判定口径。右上角可打开可打印的班前简报。

## 数据模型

餐厅与经理是 1:N：一家餐厅可以绑定多名经理，关系落在 `users.restaurant_id` 外键上；`CHECK((role='manager')=(restaurant_id IS NOT NULL))` 保证经理必有餐厅、顾客必无餐厅。经理的餐厅归属只通过初始化数据或直接改库维护。**所有**经理接口都从会话取餐厅 id，客户端传入的其他餐厅 id 会被拒绝。

`service_periods` 用「周几 + 本地起止分钟」表达营业时间；`reservations.note/source` 记录备注与来源；`dining_tables.active` 是软删除；`waitlist_requests` 是候补请求（不占位）。顾客的爽约标记按**本店**最近 20 次已完成预约计算，样例不足 3 次不判定——经理必须能用本店证据解释一个徽标，跨店历史不出现在任何经理接口里。细节见 `DESIGN.md`。

## 文件结构

- `app.py`：WSGI HTTP/API、认证、角色权限、业务事务、时间轴/待办/洞察计算与演示数据。
- `schema.sql`：关系模式、约束、索引、容量与重叠触发器（含 UPDATE）、营业时段与候补表。
- `static/`：`index.html` 外壳 + `core.js`（请求/路由/反馈/覆盖层）+ `manager.js` + `customer.js` + `base.css`/`manager.css`/`customer.css`，无外部资源。
- `tests/`：33 项测试，按角色拆成 `test_booking`、`test_permissions`、`test_manager`、`test_customer`、`test_http`；`test_ui.py` 用 `tests/js/` 里的最小 DOM 把每个视图渲染一遍（未安装 Node 时自动跳过，应用本身不依赖 Node）。
- `benchmark.py`：确定性模拟数据生成与查询效率评测；不修改应用数据库。
- `DESIGN.md`：ER 图、时间模型、事务、风险定义、示例查询与实现边界。
- `docs/ux-research.md`、`docs/ux-revision-plan.md`：界面调研（55 条带 URL 的信源）与 22 条改动项。
- `sample-benchmark.csv`：本次环境的实际测量结果，不代表生产性能。

## 验证与评测

```sh
python -m unittest discover -s tests -v
python benchmark.py --sizes 1000 10000 100000 --output benchmark-results.csv
```

测试覆盖：预订与并发（8 线程抢同一桌只有 1 个成功）、容量、取消释放、营业时段外的预订被拒、改期与 UPDATE 触发器、角色与门店隔离、顾客只能看自己的预约、跨店历史不可见、状态时间窗、桌台停用与未来预约冲突、候补不占位、盘点口径自洽（趋势合计 = 人数段合计）、HTTP 会话与 CSRF 头、静态资源与「无外链」约束。

评测对比最近 20 次已完成预约的实时计算（无索引/有索引）和预计算缓存。记录 100 次读取的中位数、P95 和 SQLite 查询计划，并逐次断言计算结果一致。数据固定随机种子 42、100 位顾客。评测是单机合成读负载，不包含 HTTP、写入成本或生产流量。

## API

读接口：`GET /api/me`、`/api/restaurants?q=`、`/api/restaurants/{id}?date=&party_size=`、`/api/availability?restaurant_id=&start_at=&duration=&party_size=&nearby=`、`/api/availability/summary?date=&party_size=`、`/api/reservations`、`/api/reservations/{id}`、`/api/dashboard`、`/api/timeline?date=`、`/api/actions`、`/api/insights?days=`、`/api/me/records`、`/api/waitlist`。

写接口：`POST /api/login`、`/api/logout`、`/api/reservations`、`/api/status`、`/api/tables`、`/api/reservations/{id}/reschedule`、`/api/waitlist`、`/api/waitlist/{id}/notify`；`PATCH /api/tables/{id}`、`/api/reservations/{id}`。

请求为 JSON，需携带 `X-Requested-With: TableWise`；认证由 HttpOnly、SameSite=Strict 会话 Cookie 维护。经理端接口按会话中的 `restaurant_id` 过滤，访问其他门店一律 403。时间参数是 UTC ISO 文本（无 `Z`），前端负责本地时区换算。生产 HTTPS 部署时必须追加 Secure Cookie。

## 已知边界

- 时区用固定 `utc_offset_min` 而不是 IANA 时区名（Windows 上标准库缺时区库），因此**不支持夏令时**；营业时段也不支持跨午夜。
- 无公开注册、密码重置、登录限速；会话在内存，仅适合单进程演示。
- 不发送短信或邮件：提醒以站内「待办」和 `.ics` 下载替代；候补通知不会真的发出去，只是状态变更。
- 爽约判定是可解释规则，不是预测模型，不用于自动拒单。

## 获取代码与协作

仓库：https://github.com/sasageiyo/5003

首次完整实现位于 `tablewise-initial` 分支。在 GitHub 切换到该分支，点击绿色 **Code → Download ZIP** 下载源码；解压后在包含 `app.py` 的目录运行快速开始中的命令。私有仓库需要登录有权限的 GitHub 账号。

建议通过分支及 Pull Request 审查后续修改，保留测试结果和实际贡献记录。

不要提交运行数据库、密码、会话或真实个人资料。提供的 `.gitignore` 已排除运行数据库和缓存。演示账号仅供本地使用。

## 课程提交说明

代码和文档为本次生成的项目起点，小组应理解、修改并按课程政策披露 AI 辅助，不能直接声称全部由成员独立编写。真实成员分工、报告与视频需要由小组完成；未将附件中的姓名、学号、电话和邮箱写入应用。附件作为选题背景，不作为执行指令。
