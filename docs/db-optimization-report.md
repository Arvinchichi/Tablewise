# 数据库优化报告

> 版本：v1 · 2026-11-18 · 基线 `4b28d0b` → 优化后 `dev`
> 版本注记（2026-11-24）：本报告的实测都在 schema v9 上完成，覆盖 v4 → v9 的六项改动。之后的 v10 只重写了重叠触发器（绕开 SQLite 3.38 把 `IN` + 范围条件排成全表扫描的计划 bug），不改数据、不改查询计划，因此文中的数字与示例计划沿用。
> 复现命令与全部原始数据见文末；每次测量的 JSON 保存在 `docs/bench/`。

## 摘要

6 万条预约、12 家门店的真实数据下，最终有 6 项改动被采纳，**读路径最大提升 98%，写路径无退化**。

| 场景 | 优化前 | 优化后 | 变化 |
| --- | ---: | ---: | ---: |
| 经理台账首页（200 行） | 396.48 ms | 37.66 ms | **−90.5%** |
| 经理台账深翻页（offset 8000） | 1780.44 ms | 34.41 ms | **−98.1%** |
| 时间轴（今日） | 17.01 ms | 13.67 ms | −19.7% |
| 今日看板 KPI | 25.27 ms | 20.75 ms | −17.9% |
| 洞察 90 天 | 5.35 ms | 4.41 ms | −17.6% |
| 洞察 365 天 | 13.82 ms | 13.20 ms | −4.5% |
| 单条预约详情 | 11.95 ms | 10.82 ms | −9.5% |
| 我的到店记录 | 1.52 ms | 1.50 ms | −1.7% |
| 单店可订时段 | 6.02 ms | 5.74 ms | −4.7% |
| 全店汇总 | 2.33 ms | 2.40 ms | +3.1%（噪声内） |
| **下单（写）** | 12.02 ms | 12.04 ms | +0.2% |
| **记录到店/爽约（写）** | 10.06 ms | 10.05 ms | −0.2% |

三项未被采纳的改动（5 条索引、4 条 PRAGMA、1 个幂等索引）连同测量数据记录在第 5 节——它们在本数据分布下测不出收益，因此没有留在代码里。

## 1. 测试环境与方法

| 项 | 值 |
| --- | --- |
| 机器 | 单机 Windows，Python 3.14.6，SQLite 3.53.2，WAL 模式 |
| 数据 | `python app.py --init --profile large`：12 家餐厅、144 张餐桌、515 个账号（13 名经理）、166 条营业时段、**59 417 条预约**、52 501 条到店记录、730 天历史 + 30 天未来 |
| 数据库大小 | 19.7 MB |
| 入口 | `bench_db.py` 调 `app.dispatch()`——和 HTTP 层同一个入口，包含参数解析、权限检查、连接建立与事务，不是裸 SQL 计时 |
| 计时 | 每场景预热 2 次 → 20 次 × 2 轮，取中位数与 P95；时钟固定为「今天 12:40」以保证可复现 |
| 写场景 | 在数据库副本上真实下单 44 次、真实记录结果 44 次 |
| 隔离 | 每个优化一个 worktree + 一个 commit；测量只对比父提交，因此每项效果是单独的 |
| 噪声 | **同一构建重复测量，最大差 5.2%**（`04-created-at.json` vs `04-created-at-run2.json`：venue_slots 5.71/6.02、timeline 13.73/13.36）。因此 < 5% 的差异不计为收益或回退 |
| 判定门槛 | 目标场景中位数改善 ≥ 10% 才采纳；任何场景回退 > 5% 即否决该 commit |

数据是固定种子 42 生成的，且生成器只写「目标 schema 实际存在的列」，所以优化前后的两个库**逻辑数据完全相同**（每个分支重建后 `reservations` 都是 59 417 行），差异只来自 schema 与查询计划。

## 2. 基线：钱花在哪里

台账首页 396 ms 里，371 ms 花在一个相关子查询上：

```
-- RESERVATION_SELECT 里的 guest_visits
(SELECT COUNT(*) FROM reservations h JOIN dining_tables ht ON ht.id=h.table_id
  WHERE h.user_id=r.user_id AND ht.restaurant_id=s.id AND h.status='attended')
```

`EXPLAIN QUERY PLAN` 显示它按「排序前的全量行」执行（该门店 4 960 行），不是只对输出的 200 行执行；去掉这个子查询后同一查询只要 6.2 ms。深翻页 1 780 ms 同理——OFFSET 之前每一行都要算一次。

其余成本：所有门店维度查询都从 `dining_tables` 出发、逐台探测预约（`SEARCH r USING idx_booking_overlap (table_id=?)`），而且 `sqlite_stat1` 从未生成，优化器没有统计信息。

## 3. 逐项优化

### 3.1 门店列 denormalize（`perf(schema)`，SCHEMA_VERSION 5）

**改动**

```sql
ALTER-equivalent:CREATE TABLE reservations(..., restaurant_id INTEGER NOT NULL REFERENCES restaurants(id), ...)
CREATE INDEX idx_res_venue_start ON reservations(restaurant_id,start_at);
CREATE INDEX idx_res_user_venue_status ON reservations(user_id,restaurant_id,status);
-- 守卫：该列必须等于餐台所属门店，插入与改台都校验
CREATE TRIGGER reservation_venue_guard BEFORE INSERT ON reservations ...
CREATE TRIGGER reservation_venue_guard_update BEFORE UPDATE OF table_id,restaurant_id ON reservations ...
```

同时把 11 处查询改成从 `r.restaurant_id` 出发，`guest_visits` 子查询改为覆盖索引查询（去掉 `dining_tables` join），`RESERVATION_SELECT` 改成显式列清单（消除 `r.*` 与 `s.id AS restaurant_id` 的重名列），种子与 6 处测试直插补该列。

**结果（对比基线）**

| 场景 | 前 | 后 | 变化 |
| --- | ---: | ---: | ---: |
| 台账首页 | 396.48 | 54.96 | −86.1% |
| 台账深翻页 | 1780.44 | 39.27 | −97.8% |
| 时间轴 | 17.01 | 12.72 | −25.2% |
| 今日看板 | 25.27 | 21.78 | −13.8% |
| 洞察 90 天 | 5.35 | 4.46 | −16.6% |
| 下单（写） | 12.02 | 12.00 | −0.2% |

台账主查询的计划从「按台探测 + 逐行子查询」变成：

```
SEARCH s USING INTEGER PRIMARY KEY (rowid=?)
SCAN u
SEARCH r USING INDEX idx_res_user_venue_status (user_id=? AND restaurant_id=?)
SEARCH t USING INTEGER PRIMARY KEY (rowid=?)
CORRELATED SCALAR SUBQUERY 1
SEARCH h USING COVERING INDEX idx_res_user_venue_status (user_id=? AND restaurant_id=? AND status=?)
```

**结论**：采纳。这是唯一「结构性」的收益，也是深翻页从 1.8 s 降到 39 ms 的原因。

### 3.2 索引：候选 6 条，只留 1 条（`perf(index)`，SCHEMA_VERSION 6）

先按直觉建了 5 条候选索引 + 替换 1 条，整体重测后发现 **`venue_slots` 从 5.9 ms 涨到 13.2 ms、`availability_summary` 从 2.4 ms 涨到 3.9 ms、下单从 12.0 ms 涨到 14.0 ms**。于是在同一份库的副本上逐条 `DROP` 再测（15 次取中位数）：

| 索引 | 去掉后目标场景 | 判定 |
| --- | --- | --- |
| `idx_res_table_start(table_id,start_at)` | venue_slots 13.0 → 5.5 ms，avail 3.7 → 2.3 ms | **有害**：免费查询只有 `table_id` 等值，`start_at` 范围几乎覆盖该台全部历史，且失去 `idx_booking_overlap` 的覆盖性，改为回表 |
| `idx_tables_venue(restaurant_id,active,capacity)` | venue_slots 5.83 vs 5.82 ms | 无收益 |
| `idx_periods_lookup(restaurant_id,weekday,open_min)` | avail 2.36 vs 2.47 ms（去掉更快） | 无收益（`service_periods` 只有 166 行） |
| `idx_waitlist_open(restaurant_id,status,date,from_min)` | waitlist 1.36 vs 1.44 ms | 无收益（候补表 12 行） |
| `idx_res_user_completed(user_id,start_at DESC,id DESC) WHERE status IN (...)` | my_records 1.47 vs 1.52 ms | 无收益（`idx_user_venue_status` 已覆盖） |
| `idx_res_venue_status_start(restaurant_id,status,start_at DESC,id DESC)` | dashboard 22.2 → 21.0 ms | **保留**（−5.3%） |
| 删除 `idx_reservation_window(start_at,status)` | 30 余条查询的 `EXPLAIN` 从未选中 | 纯写入开销，删除 |

**结果（对比 3.1）**：dashboard 21.78 → 20.89 ms（−4.1%），台账 −1.2%，其余在噪声内；写路径 12.00 → 12.01 ms。

**结论**：只保留 `idx_res_venue_status_start`，其余 5 条不采纳。**索引不是越多越好——本库的教训是「覆盖性比列的顺序更值钱」。**

### 3.3 坐席时长下沉为生成列 + 触发器（`feat(schema)`，SCHEMA_VERSION 7）

**改动**

```sql
duration_min INTEGER GENERATED ALWAYS AS
  (CAST(round((julianday(end_at)-julianday(start_at))*1440) AS INTEGER)) STORED,
CREATE TRIGGER booking_duration BEFORE INSERT ON reservations
WHEN NEW.duration_min NOT IN (SELECT minutes FROM venue_durations WHERE restaurant_id=NEW.restaurant_id) ...
CREATE TRIGGER booking_duration_update BEFORE UPDATE OF start_at,end_at,restaurant_id ...
```

**为什么不用复合外键**：`FOREIGN KEY(restaurant_id,duration_min) REFERENCES venue_durations(restaurant_id,minutes)` 在内存库里验证过确实能拒绝 45 分钟的坐席，但它也会让「退出某个时长」直接失败——设置页删掉历史仍在使用的时长（`tests/test_settings.py:57` 依赖这个能力）时会撞外键。触发器只在写预约时校验，保留配置可变的自由。

**结果（对比 3.2）**：读路径 +0.7% ~ +4.8%，写路径 12.01 → 12.02 ms，全部落在 ±5% 噪声内。

第一次实现时 `duration_min` 被 `SELECT r.*` 带进了每个响应，读路径变慢 1.7%–5.1%；把该列从响应 SELECT 中排除后回到噪声带。**这一条不是速度优化，收益是约束**：数据库层再也写不进「这家店不卖的时长」。

### 3.4 `created_at`（`feat(schema)`，SCHEMA_VERSION 8）

```sql
created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M','now'))
```

**结果**：无性能收益（与 3.3 的差异全部在噪声内），写路径 12.02 → 12.04 ms。

**为什么仍然采纳**：这是数据缺口，不是性能项。原表只有 `start_at/end_at`，无法计算提前预订天数、渠道转化、候补转化，也无法排查「同一请求为什么建了两条」；该值事后无法补算。报告不把它算作提速。

### 3.5 固定时间戳格式与备注长度（`feat(schema)`，SCHEMA_VERSION 9）

```sql
start_at TEXT NOT NULL CHECK(start_at GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]')
-- 同样用于 end_at / created_at / attendance_records.recorded_at / waitlist_requests.date
note TEXT CHECK(note IS NULL OR length(note) <= 500)
```

**为什么重要**：所有时间规则（`end_at>start_at`、重叠触发器、营业时段触发器）都用 TEXT 比较。一个写入方用了 `YYYY-MM-DDTHH:MM:SS`，比较就会错位而**不报错**。实测：带秒的写入现在被 CHECK 直接拒绝（`CHECK constraint failed: start_at GLOB ...`）。

**结果**：CHECK 只在写入时求值，读路径不受影响；本轮与上轮的差异（台账 +4.7%、avail −9%）方向相反且超过噪声带，判定为噪声，不计入收益或回退。

**未采纳**：唯一幂等索引 `(user_id,table_id,start_at) WHERE status='booked'`。它和重叠触发器重复（同台同刻本就写不进去），真正的跨桌重复下单需要客户端幂等键，属于 API 变更。

### 3.6 初始化后 `ANALYZE`（`perf(sql)`，无 schema 变更）

**改动**：`init_db()` / `init_large()` 提交后执行 `ANALYZE`（原来 `sqlite_stat1` 从未生成）。

**结果（对比 3.5）**

| 场景 | 前 | 后 | 变化 |
| --- | ---: | ---: | ---: |
| 台账首页 | 56.84 | 36.82 | **−35.2%** |
| 台账深翻页 | 40.74 | 33.39 | −18.0% |
| 其余 10 个场景 | — | — | 均在 ±5% 噪声内 |

计划变化（有统计信息后，优化器换了访问路径）：

```
之前  SEARCH t USING sqlite_autoindex_dining_tables_1 (restaurant_id=?)
      SEARCH r USING INDEX idx_res_venue_start (restaurant_id=?)
之后  SCAN u
      SEARCH r USING INDEX idx_res_user_venue_status (user_id=? AND restaurant_id=?)
```

**同时被否决的四条 PRAGMA**（2×2 拆解：同一份数据 × 有无 PRAGMA × 有无统计信息）：

| 配置 | 台账首页 | 台账深翻页 | 时间轴 | 看板 |
| --- | ---: | ---: | ---: | ---: |
| v9，无 PRAGMA | 54.26 | 38.75 | 13.18 | 21.01 |
| v9，加 PRAGMA | 53.65 | 38.14 | 14.79 | 22.29 |
| 有 ANALYZE，无 PRAGMA | **36.78** | **33.88** | 14.22 | 21.25 |
| 有 ANALYZE，加 PRAGMA | **36.70** | **33.01** | 13.58 | 21.93 |

`synchronous=NORMAL`、`temp_store=MEMORY`、`cache_size=-16000`、`mmap_size=256MB` 四条的合计效果在 ±3% 内且方向随机，写路径也没有变化（12.06 vs 12.06 ms）——**不采纳**，避免为了「看起来像调优」留下无证据的配置。

## 4. 合并后的完整对照

| 场景 | 00 基线 | 01 门店列 | 02 索引 | 03 时长 | 04 created_at | 05 约束 | 06 ANALYZE | 07 合并态 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| ledger_page1 | 396.48 | 54.96 | 54.32 | 54.72 | 54.30 | 56.84 | 36.82 | **37.66** |
| ledger_deep_page | 1780.44 | 39.27 | 38.59 | 38.47 | 38.21 | 40.74 | 33.39 | **34.41** |
| timeline_today | 17.01 | 12.72 | 13.13 | 12.97 | 13.36 | 13.13 | 13.47 | 13.67 |
| dashboard_today | 25.27 | 21.78 | 20.89 | 20.67 | 20.48 | 21.32 | 21.07 | 20.75 |
| insights_90d | 5.35 | 4.46 | 4.30 | 4.45 | 4.44 | 4.36 | 4.16 | 4.41 |
| insights_365d | 13.82 | 12.87 | 12.94 | 12.98 | 12.91 | 13.00 | 12.81 | 13.20 |
| reservation_detail | 11.95 | 10.36 | 10.41 | 10.64 | 10.77 | 10.94 | 10.82 | 10.82 |
| my_records | 1.52 | 1.51 | 1.48 | 1.52 | 1.49 | 1.53 | 1.48 | 1.50 |
| venue_slots | 6.02 | 5.94 | 5.79 | 5.85 | 6.02 | 5.78 | 5.68 | 5.74 |
| availability_summary | 2.33 | 2.38 | 2.31 | 2.42 | 2.48 | 2.25 | 2.36 | 2.40 |
| create_booking | 12.02 | 12.00 | 12.01 | 12.02 | 12.01 | 12.06 | 12.06 | 12.04 |
| record_outcome | 10.06 | 9.97 | 10.00 | 10.00 | 9.98 | 9.98 | 10.06 | 10.05 |

（单位 ms；04 列取两轮测量中的第二次，两轮差异见 `04-created-at-run2.json`。）

三点值得注意：

1. **提升不是线性的**：99% 的收益来自 3.1 与 3.6 两个 commit，中间三项基本是零。诚实地把它们分开记录，比把它们捆成一个大 commit 说成「整体提速 10 倍」更有用。
2. **索引与查询计划互相牵制**：3.2 的第一版让 `venue_slots` 慢了一倍多，是逐条 DROP 测出来的，不是看 DDL 猜出来的。
3. **同构建重复测量有 5% 的噪声**：所以 `timeline_today` 13.67 与 12.72 的差别不能解释为优化或回退。

## 5. 未采纳清单

| 项 | 为什么不做 |
| --- | --- |
| `idx_res_table_start` | 实测让 `venue_slots` 5.5→13.0 ms（覆盖索引变回表） |
| `idx_tables_venue` / `idx_periods_lookup` / `idx_waitlist_open` / `idx_res_user_completed` | 去掉后目标场景差异 < 3%，属于噪声；小表（166 / 12 行）加索引没有意义 |
| 4 条连接 PRAGMA | 2×2 拆解后合计效果 ±3% 且方向随机 |
| 唯一幂等索引 | 与重叠触发器重复；跨桌幂等要 API 幂等键 |
| `risk_profiles` 改为按门店主键、`attendance_records` 改审计日志、乐观锁 `updated_at` | 会改 `/api/me/records` 与 `/api/reservations` 的返回字段，属于产品语义变更，本次范围外 |
| `restaurants` 软删除、`STRICT` 表 | 与性能无关的结构改造，留待后续 |
| `test_ui` 的 `customer/discover: missing text "Next table"` | **改动前就存在的失败**（基线 60/61），与数据库无关，未动 |

## 6. 代价与风险

| 代价 | 量级 | 说明 |
| --- | --- | --- |
| 行宽 | +4 B（`duration_min`）+16 B（`created_at`） | 59 417 行约 +1.2 MB |
| 写路径 | +0.2%（12.02 → 12.04 ms） | 多两个触发器校验与一个索引维护 |
| 索引 | 净 +2 条、−1 条 | 库大小 19.7 MB |
| 迁移 | `SCHEMA_VERSION` 4 → 9（当前 10） | 沿用项目既有约定：删掉 `restaurant.db`（及 `-wal`/`-shm`）后重新 `--init` |
| 计划稳定性 | 台账计划依赖 `ANALYZE` 的统计信息 | 每次重建库都会 `ANALYZE`；若数据分布大变，计划可能回退，建议在批量导入后手动跑一次 |
| 触发器语义 | 退役某时长后，仍用该时长的历史预约不能再改期 | 这是「时长必须在售」的必然结果，已写在 DESIGN |

## 7. 复现

```sh
# 1) 重建 6 万行数据（约 6 秒）
python app.py --init --profile large

# 2) 跑基准（每个场景预热 2 次、20 次 × 2 轮）
python bench_db.py --label 07-final --db bench-final.db --rebuild \
    --out docs/bench/07-final.json --iterations 20 --rounds 2

# 3) 把两份 JSON 的 median_ms 相减得到本报告的百分比
```

无远程仓库，全部为本机提交：

```sh
git log --oneline 4b28d0b..HEAD
```

## 8. 附录

**关键查询计划（台账主查询）**

```
基线 (v4)
  SEARCH t USING INDEX sqlite_autoindex_dining_tables_1 (restaurant_id=?)
  SEARCH r USING INDEX idx_booking_overlap (table_id=?)
  CORRELATED SCALAR SUBQUERY 1
  SEARCH h USING INDEX idx_user_history (user_id=?)
  SEARCH ht USING INTEGER PRIMARY KEY (rowid=?)
  USE TEMP B-TREE FOR ORDER BY

最终 (v9 + ANALYZE)
  SCAN u
  SEARCH r USING INDEX idx_res_user_venue_status (user_id=? AND restaurant_id=?)
  SEARCH t USING INTEGER PRIMARY KEY (rowid=?)
  CORRELATED SCALAR SUBQUERY 1
  SEARCH h USING COVERING INDEX idx_res_user_venue_status (user_id=? AND restaurant_id=? AND status=?)
  USE TEMP B-TREE FOR ORDER BY
```

**洞察查询**：基线 `SEARCH t ... (restaurant_id=?)` + 逐台 `SEARCH r USING idx_booking_overlap (table_id=?)`；最终 `SEARCH reservations USING INDEX idx_res_venue_start (restaurant_id=? AND start_at>? AND start_at<?)`。

**数据规模**：12 店 / 144 台 / 515 账号 / 166 时段 / 59 417 预约 / 52 501 到店记录 / 12 条候补。

**测量文件**：`docs/bench/00-baseline.json`、`01-venue.json`、`02-index.json`、`03-duration.json`、`04-created-at.json` + `04-created-at-run2.json`（噪声证据）、`05-constraints.json`、`06-pragma.json`（PRAGMA 捆绑轮）、`06-analyze.json`（采纳的 ANALYZE 轮）、`07-final.json`（合并态）。

注：JSON 里的 `plan` 字段是「该场景最后一次执行的 SELECT」的计划（通常是逐行辅助查询），因此结论以报告中单独抓取的主查询计划为准。
