# Design notes

## Architecture

Browser → JSON/HTTP → Python WSGI service → SQLite (WAL + foreign keys).

```mermaid
erDiagram
  RESTAURANTS ||--o{ USERS : "has managers"
  USERS ||--o{ RESERVATIONS : makes
  RESTAURANTS ||--o{ DINING_TABLES : contains
  DINING_TABLES ||--o{ RESERVATIONS : allocated
  RESERVATIONS ||--o| ATTENDANCE_RECORDS : records
  USERS ||--o| RISK_PROFILES : summarizes
```

实体表以用户、餐厅、餐桌、预约为中心，字段依赖主键，按 3NF 组织。餐厅与经理是 1:N：关系落在 `users.restaurant_id` 外键，一家餐厅可有多名经理，每名经理只属于一家餐厅。`CHECK((role='manager')=(restaurant_id IS NOT NULL))` 把角色与归属的一致性交给数据库；`idx_restaurant_managers` 支持同店经理查询。经理归属只由初始化数据或直接改库维护，应用不提供绑定界面。Attendance 与预约状态有受控冗余：状态支持业务检索，attendance 保存操作人与时间。风险缓存是有意的反规范化，应用在记录终态的同一事务内刷新。直接绕过应用修改历史后需要重建缓存。

## Concurrency and consistency

预约写入先执行 `BEGIN IMMEDIATE` 获取 SQLite 写事务，再通过数据库触发器检查容量和重叠，最后提交。SQLite 串行化写者，其他写者等待最多 15 秒。区间使用 `[start_at,end_at)`，因此前一预约结束时可以立刻开始下一预约。状态取消释放桌位；已完成历史保留占用，避免历史重复插入。外键、CHECK、唯一约束和触发器构成第二层防线。

出席状态的更新、attendance 记录、风险缓存刷新在一个事务中执行，失败自动回滚。允许取消开始前的预约；到店只能在开始后记录；爽约只能在结束后记录。经理只能操作自己所属餐厅的预约与餐桌；同店多名经理共享同一权限。顾客只能读取自己的预约。

**数据库触发器约束 INSERT；当前应用不提供改期、修改桌位和直接更新容量的接口。将来添加这些接口需要同等 UPDATE 触发器和事务验证。**

## Manager workspace

经理登录后直接进入工作台，不显示 Discover、餐厅卡片、可用餐桌展开或顾客预约台账；顾客界面保持原样。工作台一次 `GET /api/dashboard` 取得指标、餐厅摘要、同店经理和餐桌清单，再按「时间范围 / 状态 / 餐桌」拉取预约列表。三个筛选都下推为 SQL 谓词（而非取回 200 行后在前端过滤），因此历史记录不会被「最新 200 条」挤掉；`scope=all` 用 `(start_at<now) ASC` 把未来预约排在前面，未来按升序、历史按降序。新增餐桌是工作台唯一的写入入口，餐厅由会话决定，前端不再传 `restaurant_id`。

## No-show risk

最近 20 次已完成预约（attended/no_show），按 UTC 开始时间及主键倒序。取消与尚未结束的 booked 不计入分母。已完成次数至少 3 次，且爽约比例 >=30% 时标记为高风险。这是可解释的课程规则，不是训练出的预测模型；不使用其比例推断个体到店概率。

经理统计自己餐厅未来 booked 中不重复顾客的标记人数与比例，也提供预约总量、订位人数、涉及标记顾客的预约数量。所有经理指标都以 `users.restaurant_id` 为范围，同店经理看到相同数字。跨店历史与个体风险档案不返回经理界面。样本较小时仍有群体反推风险，生产系统应设置最小聚合人数。前端展示人数是已预约席位数，不是概率预测。

风险规则不依赖日历滚动窗口，因此仅终态变化时刷新即可。若改为过去 90 天规则，需要定时失效/重建。演示不包含智能排队预测；空闲时段查询承担当前可用性功能。

## Indexes and sample queries

```sql
-- One customer's history; idx_user_history supports user filtering and time order.
SELECT * FROM reservations WHERE user_id = 1 ORDER BY start_at DESC LIMIT 20;

-- A manager's ledger: every booking of the restaurant the manager belongs to.
SELECT r.* FROM reservations r JOIN dining_tables t ON t.id = r.table_id
WHERE t.restaurant_id = ? ORDER BY r.start_at DESC LIMIT 200;

-- Co-managers of a restaurant; idx_restaurant_managers supports this lookup.
SELECT name FROM users WHERE restaurant_id = ? ORDER BY name;

-- Manager workspace: upcoming bookings of one restaurant, soonest first.
SELECT r.* FROM reservations r JOIN dining_tables t ON t.id = r.table_id
WHERE t.restaurant_id = ? AND r.start_at >= ? AND r.status = ?
ORDER BY r.start_at LIMIT 200;

-- A table's overlapping active allocations; parameters are UTC.
SELECT id FROM reservations
WHERE table_id = ? AND status IN ('booked','attended','no_show')
  AND start_at < ? AND end_at > ?;

-- Recompute recent completed outcomes; cancellations excluded.
SELECT COUNT(*) completed, SUM(status='no_show') no_shows
FROM (SELECT status FROM reservations WHERE user_id = ?
  AND status IN ('attended','no_show')
  ORDER BY start_at DESC,id DESC LIMIT 20);

-- Cached query, primary-key lookup.
SELECT completed,no_shows,flagged FROM risk_profiles WHERE user_id = ?;
```

组合索引可缩小候选范围，但重叠查询的两个范围条件不能同时完整利用 B-tree，应在真实数据分布下用 EXPLAIN QUERY PLAN 和基准测量确认收益。

## Security and scope

PBKDF2-SHA256（200000 次、随机盐）、随机会话令牌、8 小时过期、HttpOnly/SameSite Cookie、写接口自定义头（且不启用 CORS）、参数化 SQL、基于角色和资源归属的权限检查。经理的餐厅归属在登录时写入会话，之后每个经理接口都按该 `restaurant_id` 过滤并要求资源归属一致；改绑餐厅后需要重新登录才会生效。经理读取其他餐厅的可用桌、预约或指标一律返回 403。页面用 textContent 渲染动态字符串。

这是本地教学实现：内存会话只适用于单进程，过期条目尚无后台清理；无公开注册、密码重置、登录限速、支付、通知、评价或餐厅营业日历；不代表生产安全审计。标准库 WSGI server 仅监听 localhost。实际部署应使用生产服务、TLS、持久会话和限速。演示账号预置，避免自助注册与越权升级。

SQLite 适合可复现课堂演示，写吞吐受单写者模型限制。扩展到 PostgreSQL 时应考虑排他区间约束及数据库事务重试。

## References

Python documentation: sqlite3, wsgiref, hashlib, unittest. SQLite documentation: transactions, WAL, CREATE TRIGGER, EXPLAIN QUERY PLAN. Implementation uses standard APIs; no external application code or datasets are incorporated. Bibliographic references in the team form have not been independently verified.
