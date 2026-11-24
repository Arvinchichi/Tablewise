# Design notes

## Architecture

Browser → JSON/HTTP → Python WSGI service → SQLite (WAL + foreign keys).

前端没有构建步骤：`index.html` 只是外壳，`core.js` 提供请求、路由、反馈与覆盖层，`manager.js` / `customer.js` 各自渲染一端，`base.css` 是共享令牌与组件，两端各有一份样式补充。视图由脚本渲染，因此两端可以并行开发而不改同一个文件。

```mermaid
erDiagram
  RESTAURANTS ||--o{ USERS : "has managers"
  RESTAURANTS ||--o{ DINING_TABLES : contains
  RESTAURANTS ||--o{ SERVICE_PERIODS : opens
  RESTAURANTS ||--o{ VENUE_DURATIONS : sells
  RESTAURANTS ||--o{ WAITLIST_REQUESTS : receives
  RESTAURANTS ||--o{ RESERVATIONS : "hosts (denormalised)"
  USERS ||--o{ RESERVATIONS : makes
  USERS ||--o{ WAITLIST_REQUESTS : asks
  DINING_TABLES ||--o{ RESERVATIONS : allocated
  RESERVATIONS ||--o| ATTENDANCE_RECORDS : records
  USERS ||--o| RISK_PROFILES : summarizes
```

实体表以用户、餐厅、餐桌、营业时段、预约为中心，字段依赖主键，按 3NF 组织。餐厅与经理是 1:N：关系落在 `users.restaurant_id` 外键；`CHECK((role='manager')=(restaurant_id IS NOT NULL))` 把角色与归属的一致性交给数据库。`service_periods` 按「周几 + 餐段」存本地分钟数，一家餐厅一周最多 14 条；`venue_durations` 是一张只含「这家店卖哪几种坐席时长」的多值表（60/90/120），`restaurants.slot_interval_min` 存起始时间的网格（15–120 分钟）。`dining_tables.active` 是软删除，保留历史预约外键。`waitlist_requests` 只是「有空位请通知我」的请求，**不占用桌位**，因此与 `reservations` 没有外键关系。`attendance_records` 与预约状态是有意的受控冗余；`risk_profiles` 是有意的反规范化缓存；`reservations.confirmed_at/confirmed_by` 与 `status` 正交——「餐厅已确认」不是生命周期状态，取消/改期后仍要能单独判断。

`reservations` 有两处刻意的反规范化，都由数据库守住一致性：

- `restaurant_id` 复制自所属餐桌。门店维度查询（时间线、台账、看板、洞察）因此是一次索引范围扫描，而不是「枚举该店的台、再逐台回查」。两个守卫触发器（插入、改台/改门店）保证它永远等于 `dining_tables.restaurant_id`，种子脚本或手工 SQL 都绕不过。
- `duration_min` 是 `julianday` 差值的 STORED 生成列，`booking_duration` 触发器要求它属于该店在售时长。不用复合外键，是为了保留「退役某个时长」的自由（设置页会删掉历史仍在用的时长），校验只发生在写预约时。

`created_at` 记录下单时刻（UTC，与其它时间戳同格式）：提前预订天数、渠道转化、重复提交排查都需要它，且事后无法补算。

## Time model

数据库里的 `start_at` / `end_at` 是没有时区后缀的 UTC ISO 文本，精确到分钟。营业时段用**餐厅本地时钟**表达（周几 + 从午夜起的分钟数），所以每家餐厅带一个 `utc_offset_min`（演示数据为 480，即 UTC+8），服务端用它把 UTC 换算成餐厅时钟再判断营业时段。

不用 IANA 时区名，是因为 Windows 上的 Python 标准库 `zoneinfo` 没有可用时区库，引入 `tzdata` 会破坏「无第三方依赖」。代价是不支持夏令时——本项目面向固定时区的本地演示，这个取舍写在 `README.md` 的限制里。跨午夜的营业时段（例如 22:00–02:00）不支持：`close_min` 必须大于 `open_min`，且一次预约必须落在同一个本地日期内。

## Concurrency and consistency

预约写入先执行 `BEGIN IMMEDIATE` 获取 SQLite 写事务，再在应用层检查容量与重叠，最后由数据库触发器兜底。SQLite 串行化写者，其他写者等待最多 15 秒。区间使用 `[start_at,end_at)`，因此前一预约结束时可以立刻开始下一预约。状态取消释放桌位；已完成历史保留占用。

触发器有十条，是五类约束各自的「插入 + 更新」一对：**容量**、**重叠**、**营业时段**、**坐席时长**、**门店归属**。成对出现是改期功能的前提——只拦截 INSERT 的话，`UPDATE start_at` 会绕过全部约束。营业时段触发器不依赖应用层参数：它用 `strftime` 按 `restaurants.utc_offset_min` 把 `NEW.start_at` / `NEW.end_at` 换算成本地星期与分钟，要求整段落在同一本地日的某个 `service_periods` 内；坐席时长触发器拿 `duration_min` 生成列去比 `venue_durations`；门店归属触发器保证 `reservations.restaurant_id` 与餐桌一致。这些规则都在库里，因此种子脚本、导入脚本或手工 SQL 都绕不过。改期在一个 `BEGIN IMMEDIATE` 事务里完成；失败回滚，不会留下半改状态。改期还会清空 `confirmed_at`：顾客确认的是那个时间，不是那张桌子。

出席状态的更新、attendance 记录、风险缓存刷新在一个事务中执行。允许取消开始前的预约；到店只能在开始后记录；爽约只能在结束后记录。经理只能操作自己所属餐厅的预约与餐桌；同店多名经理共享同一权限。顾客只能读取自己的预约。

## Manager workspace

经理登录后直接进入 **Today**，一屏给出「这个班现在要做什么」：

- **KPI 条**：`today` 段一次算好四张卡——**今日预订数**与**今日人数**（当天全部非取消，含已记结果的）、**此刻占座**（`start_at <= now < end_at` 的 party_size 之和 / 可售席位数）、**待处理数**。前两张卡的副标题给出「还剩多少」（`remaining_bookings/remaining_guests`），这样一天结束时数字不会归零，也不会与同一屏的时间轴和 `Handled today` 打架。`/api/dashboard` 顶层的 `bookings/guests/customers` 是「所有未来日期」的汇总，只用于人数与风险徽标，不参与这四张卡。
- **待办清单**（`/api/actions`）：服务端把五类信号按紧急度排序后下发，每条带「事实 + 建议 + 一个动作」：迟到未到（`start_at + 15min` 仍 `booked`）、已结束未记结果（`end_at` 已过仍 `booked`）、一小时内开始、需提前确认的顾客、大桌或有备注。阈值是常量（`LATE_GRACE_MIN`、`IMMINENT_MIN`），便于测试。事实里的时间按餐厅时钟渲染（存的是 UTC，服务端按 `utc_offset_min` 换算）。
- **已确认与折叠**：「需提前确认」的那一条直接给 `Mark confirmed`，抽屉里也可确认/撤销；已确认、已取消、已记结果的当日订位不再进入待办，折叠到 `Handled today · N` 里。确认只在开席前、只有本店经理可做。
- **桌台时间轴**（`/api/timeline?date=`）：每桌一行，横轴是营业时段，预订块按餐厅时钟定位；块外圈小于 15 分钟交接的标斜纹（`tight`），落在营业时段外的用虚线弱化。后者现在只作为数据异常的信号——写入路径与触发器都不允许越界，冲突检测同样保留为防御。
- **台账**（`/api/reservations`）：按天分组，行内给顾客徽标（需提前确认 / 常客 / 首访 / 爽约比）与确认状态，筛选下推为 SQL，`total` 与 `LIMIT` 分开返回，不再静默截断。
- **设置**：营业时段逐周几增删改（`POST/PATCH/DELETE /api/service-periods`）、订位规则（网格与可售时长，`PATCH /api/settings`）、桌台改容量与停用/启用（有未来预约时拒绝）、候补列表与「通知」。缩短或关闭某天时，若已有未来预订会落到新时段之外，整笔改动被拒绝并报出数量。
- **洞察**：区间可配（7/14/30/90 天或自定义起止日期，`GET /api/insights?days=|from=&to=`），折线图带纵横坐标轴、网格与每日数字表，来源改饼图，人数段表格给出「完成数 + 爽约率」，以及判定口径说明。序列按天补零：没有预订的日子也是线上的一个点。

状态操作由时间窗决定，前端不再自己拼按钮：未开始 → 取消；已开始未结束 → 到店；已结束 → 到店 / 爽约。提交后该行锁定为结果。这修掉了旧版「结束后同时出现 Attended 与 No-show」的问题。

## Guest history and no-show signal

规则：某顾客在**该餐厅**最近 20 次已完成预约（attended/no_show）中，完成次数 ≥ 3 且爽约比例 ≥ 30% 时标记为「需提前确认」。取消与尚未结束的 booked 不计入分母。

**按餐厅而不是跨店计算**是有意的：经理必须能用自己看得见的证据解释一个徽标，跨店聚合会让「本店的行家」变成无法申辩的标签，也会把别家店的经营数据泄露给这家店。`store_stats()` 用窗口函数（`ROW_NUMBER() OVER (PARTITION BY user_id ...)`）取每人的最近 20 条，一次查询覆盖整页。

`risk_profiles` 仍是全站级缓存（`refresh_risk()` 在终态变更时刷新），只用于顾客查看自己的记录（`/api/me/records`）；经理端不读它。措辞上避免「flag / risky」，统一为「Needs confirmation」，并在详情抽屉里给出样本量。

这是可解释的课程规则，不是训练出的预测模型；不使用人口学特征，不做自动拒单，不跨店共享。

## Customer journey

搜索 → 餐厅详情（营业时间、地址、电话、人均、**坐席时长**、可订时段）→ 选时段 → **确认步骤**（时间、**时长**、桌号、人数、备注、政策）→ 提交。查询结果卡片不再直接下单——旧版点一下桌号就写库，误触即订。坐席时长来自 `venue_durations`，换时长会重新算「最后一个还能开席的时间」：120 分钟的桌子比 60 分钟的更早收。时段条按餐段分组，展示当日整段网格（`open` / `full` / `past`）：满位灰显且可点开就近时段与候补，顾客端不再只看到前六个可订时间。

没有空位时给出邻近时段，并提供「有空位通知我」：写入 `waitlist_requests`，**不锁位**，返回文案明确写「This does not hold a table」。经理在设置页可以把请求标记为已通知。

「我的预订」按 Upcoming / Past 分卡，支持取消（二次确认）、加备注、下载 `.ics`；被餐厅确认过的订位会显示 `Confirmed by restaurant`。页脚显示顾客自己的到店记录与判定口径——被评估的人应该能看到同一份数据。

## Rendering model

没有框架，所以「不刷新整页」必须自己实现。`core.js` 把渲染分成两种：

- **硬渲染**（`render()`）：切换页面时用。清空 `#view`、画骨架屏、再建新页面。导航本来就要换内容，骨架屏在这里是诚实的。
- **软渲染**（`refresh()`）：同一页数据变了之后用。新页面先在屏幕外建好（一个游离的 `div`），成功后再**一次性**换进去；期间读者看到的页面一像素不动。失败时保留旧页面并只弹提示，不用错误页顶掉一张能用的界面。滚动位置在换入前记下、换入后恢复——旧版整页重建会把长页面（设置、洞察）弹回顶部。同时用递增的 `renderSeq` 丢弃过期响应：连点两下时先发的请求不许覆盖后发的。

高频控件根本不走整页渲染，只改自己那一块：

- 台账的筛选：`scope/status/table` 的 `<select>` 节点不重建，换的只有下方的结果区与「N booking(s) match」。
- 时间轴的日期箭头：只请求并替换时间轴，KPI、待办、表头都不动。
- 顾客端的 party / date / sitting：只重画时段条，控件保留节点与焦点；点某个时段只翻转 `aria-pressed`，不重建整条时段。
- 洞察的区间：只换报告区，日期输入框跟着回显。

等待超过 140 ms 才给 `.is-busy` 变暗；本地请求通常 10 ms 内返回，所以正常情况下屏幕完全不闪。骨架屏只留给「本来就没有内容」的首次加载。提示消息（`#status`）是固定在底部的浮层，不再占据文档流——否则每次操作都会把页面往下推 58 px 再弹回去。

## Accessibility and constraints

页面用 `role="status"` 播报状态，字段错误用 `role="alert"` 并就近显示；表格有 `caption` 与 `th[scope]`，窄屏用 `stack-mobile` 堆成卡片；`*:focus-visible` 有可见描边；指针目标 ≥ 40px 高。零第三方依赖：没有框架、图标库、图表库或 CDN 请求，时间轴和折线图都是手写 DOM/SVG。

## Indexes and sample queries

```sql
-- One customer's history; idx_user_history supports user filtering and time order.
SELECT * FROM reservations WHERE user_id = 1 ORDER BY start_at DESC LIMIT 20;

-- A manager's ledger: every booking of the restaurant the manager belongs to.
-- No table join is needed for the filter: idx_res_venue_status_start covers it.
SELECT * FROM reservations WHERE restaurant_id = ? ORDER BY start_at DESC LIMIT 200;

-- Today's timeline for one venue (idx_res_venue_start on restaurant_id,start_at).
SELECT * FROM reservations
WHERE restaurant_id = ? AND status <> 'cancelled'
  AND start_at < ? AND end_at > ? ORDER BY start_at;

-- Per-guest outcome counts for one venue, most recent 20 each (SQLite window function).
SELECT user_id, COUNT(*) completed, SUM(no_show) no_shows FROM (
  SELECT h.user_id, (h.status='no_show') no_show,
         ROW_NUMBER() OVER (PARTITION BY h.user_id ORDER BY h.start_at DESC, h.id DESC) rn
  FROM reservations h
  WHERE h.restaurant_id = ? AND h.status IN ('attended','no_show')
) WHERE rn <= 20 GROUP BY user_id;

-- A table's overlapping active allocations; parameters are UTC.
SELECT id FROM reservations
WHERE table_id = ? AND status IN ('booked','attended','no_show')
  AND start_at < ? AND end_at > ?;

-- Is a requested slot inside a service period? (venue clock, weekday 0=Monday)
SELECT * FROM service_periods
WHERE restaurant_id = ? AND weekday = ? AND open_min <= ? AND close_min >= ?;

-- The containment rule the trigger enforces, as a query: rows that would be stranded.
SELECT r.id FROM reservations r
JOIN dining_tables t ON t.id = r.table_id JOIN restaurants s ON s.id = t.restaurant_id
WHERE NOT EXISTS (
  SELECT 1 FROM service_periods p WHERE p.restaurant_id = s.id
    AND p.weekday = (CAST(strftime('%w', r.start_at, (s.utc_offset_min || ' minutes')) AS INTEGER) + 6) % 7
    AND p.open_min <= CAST(strftime('%H', r.start_at, (s.utc_offset_min || ' minutes')) AS INTEGER) * 60
                   + CAST(strftime('%M', r.start_at, (s.utc_offset_min || ' minutes')) AS INTEGER)
    AND p.close_min >= CAST(strftime('%H', r.end_at, (s.utc_offset_min || ' minutes')) AS INTEGER) * 60
                    + CAST(strftime('%M', r.end_at, (s.utc_offset_min || ' minutes')) AS INTEGER)
);

-- "Needs you now" from the other side: booked, never confirmed, already ended.
SELECT id, start_at FROM reservations
WHERE restaurant_id = ? AND status = 'booked' AND confirmed_at IS NULL AND end_at <= ?;
```

索引与计划是在 6 万行数据上量出来的，不是按 DDL 猜的：逐条 `DROP INDEX` 再测之后，只有 `idx_res_venue_start`、`idx_res_venue_status_start`、`idx_res_user_venue_status` 三条留了下来，其中「按台 + start_at」那条反而让可订时段查询慢了一倍（覆盖索引变回表）。台账的最终计划依赖 `ANALYZE` 的统计信息，所以每次 `--init` 末尾都会执行 `ANALYZE`。完整的前后数据、被否决的候选与复现命令见 [`docs/db-optimization-report.md`](docs/db-optimization-report.md)。

## Performance notes

大数据档（`python app.py --init --profile large`）用于压测与演示：12 店、144 台、515 个账号、约 6 万条预约。`bench_db.py` 走 `dispatch()` 的真实请求路径取样，输出 JSON 便于逐次对比。在这份数据上，优化前后：台账首页 396 → 38 ms、深翻页 1780 → 34 ms、时间轴 17.0 → 13.7 ms，写路径不变（12.0 ms）。

## Security and scope

PBKDF2-SHA256（200000 次、随机盐）、随机会话令牌、8 小时过期、HttpOnly/SameSite Cookie、写接口自定义头（且不启用 CORS）、参数化 SQL、基于角色和资源归属的权限检查。

`PATCH` 也走同一套校验：`/api/tables/{id}`、`/api/reservations/{id}`、`/api/service-periods/{id}` 与 `/api/settings` 都要求会话中的餐厅/用户与资源归属一致；顾客只能改自己的备注，经理只能改自己餐厅的桌台、营业时段与规则，也只有本店经理能标记「已确认」。删除营业时段走 `DELETE /api/service-periods/{id}`，同样要求自定义请求头与会话。

这是本地教学实现：内存会话只适用于单进程；无公开注册、密码重置、登录限速、支付、短信/邮件通知、评价与餐厅假日日历（只有周几的常规营业时段）。标准库 WSGI server 仅监听 localhost。实际部署应使用生产服务、TLS、持久会话和限速。

SQLite 适合可复现课堂演示，写吞吐受单写者模型限制。扩展到 PostgreSQL 时应考虑排他区间约束、`tstzrange` 与数据库事务重试。

## References

Python documentation: sqlite3（含窗口函数）、wsgiref、hashlib、unittest。SQLite documentation: transactions、WAL、CREATE TRIGGER、EXPLAIN QUERY PLAN、window functions。实现只使用标准库；前端无任何外部资源。调研依据见 [`docs/ux-research.md`](docs/ux-research.md)，改动项见 [`docs/ux-revision-plan.md`](docs/ux-revision-plan.md)。
