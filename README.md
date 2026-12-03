# TableWise — Smart Restaurant Reservation and No-Show Risk Management

Track 1 数据库应用开发课程项目。Python 3.10+，标准库后端 + SQLite + 原生 HTML/CSS/JavaScript。

## 快速开始

```sh
python app.py --init                  # 建库：3 家餐厅、约 4,400 条预约（近一年 + 3 天未来）、今天的班次
python app.py --init --profile story  # 9 条剧本 + 两个卖满场次（19 行）；API 测试跑这一档
python app.py --init --profile large  # 12 店 / 144 桌 / 515 账号（13 名经理）/ 约 6 万预约
python app.py                         # 打开 http://127.0.0.1:8000
```

Windows 用 `py`。已有数据库会拒绝覆盖；schema 版本不符会明确报错，删掉 `restaurant.db`（及 `-wal`/`-shm`）后重新 `--init`。

默认档还会补：一整年历史（Sora 周一休市）、三种来源、四档人数、6 条候补、一条 10 分钟交接、两个卖满场次（Ember 20:00 六桌、Sora 全天两个吧台），以及近 30 天约一成半爽约（Alex 会亮徽标）；种子确定性，条数随运行日期差几行。

## 账号

密码统一 `Demo12345!`。Jade 由两位经理共管，Sora 暂无经理。

| 邮箱                 | 角色         | 餐厅             |
| ------------------ | ---------- | -------------- |
| customer@demo.test | 顾客（历史含爽约）  | —              |
| manager@demo.test  | 经理         | Jade & Juniper |
| manager2@demo.test | 经理         | Jade & Juniper |
| manager3@demo.test | 经理         | Ember Kitchen  |
| newbie@demo.test   | 顾客（没有到店记录） | —              |
| other@demo.test    | 顾客（记录良好）   | —              |

## 餐厅

| 餐厅             | 网格    | 坐席            | 餐桌                 | 营业                             |
| -------------- | ----- | ------------- | ------------------ | ------------------------------ |
| Jade & Juniper | 30 分钟 | 60 / 90 / 120 | 6 张（2/2/4/4/6/8 座） | 午 11:30–14:30、晚 17:30–22:00，全周 |
| Ember Kitchen  | 15 分钟 | 60 / 90       | 6 张（2/2/4/4/6/8 座） | 午 12:00–14:30、晚 17:00–23:00，全周 |
| Sora Dining    | 30 分钟 | 120           | 2 张（8 座吧台）         | 仅晚 18:00–22:30，周一休             |

## 顾客

- 搜索 → 详情（地址、电话、价位、营业时间、坐席时长、可订时段）→ 选时长与时段 → 选桌 → 确认（时间/时长/桌号/人数/备注/政策）→ 预订。
- 时段条按午市/晚市分组，列出当日该坐席时长的整段网格：售罄灰显，点开给就近时段与候补（不占位）；底部标最晚开席时间，换坐席时长会前移。换人数、日期、时长只重画时段条。
- My bookings 分 Upcoming / Past：可取消、加备注、下载 `.ics`；被餐厅确认过的显示 `Confirmed by restaurant`；页面底部是自己的到店记录与判定口径（20 次窗口、至少 3 次样本）。

## 经理

- 登录进 Today：4 个 KPI（今日预订、预期人数、占座率、待处理）和待办清单（迟到未到 / 已结束未记结果 / 一小时内开始 / 需提前确认 / 大桌与备注），每条都带动作。
- 需提前确认的可以直接 `Mark confirmed`；已确认、已取消、已记结果的折叠进 `Handled today`。
- 桌台时间轴每桌一行，横轴是营业时段，交接小于 15 分钟标斜纹。
- 台账按天分组，行内有顾客徽标与确认状态；筛选在 SQL 里执行并显式显示总数。
- 设置页可编辑营业时段（逐周几增删改）、订位规则（起始时间网格、可售时长）、桌台容量与启停，以及候补列表（可标记已通知）。
- 洞察页区间可自选（预设或自定义），折线图带坐标轴与图例，来源是饼图，人数段表格给出爽约率；右上角可打印班前简报。

## 更多

- 数据模型、时间模型、约束与示例查询见 [DESIGN.md](DESIGN.md)；数据库优化前后对照见 [docs/db-optimization-report.md](docs/db-optimization-report.md)。
- 测试：`python -m unittest discover -s tests -v`（80 项，未装 Node 时跳过视图渲染检查）。
