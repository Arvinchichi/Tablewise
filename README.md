# TableWise — Smart Restaurant Reservation and No-Show Risk Management

Track 1 数据库应用开发课程项目。Python 3.10+，标准库后端 + SQLite + 原生 HTML/CSS/JavaScript，无第三方运行依赖。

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

初始化创建 3 家餐厅、18 张餐桌、5 个演示账号、4 条已结束的历史预约和 3 条未来预约；Jade & Juniper 由两位经理共管，Ember Kitchen 一位经理，Sora Dining 暂无经理。未来预约让经理工作台一登录就有待办可看。重复初始化会拒绝覆盖已有数据库。数据库带 `user_version` 校验，用旧结构的 `restaurant.db` 启动会明确报错，需删除后重新初始化。

1. 顾客登录，搜索餐厅，选择未来的日期、人数和时长，查询可用餐桌并预约。
2. Reservations 查看自己的预约，可以在开始前取消。
3. 退出，经理登录直接进入工作台：顶部是所属餐厅的指标与餐桌摘要，中间是带「时间范围 / 状态 / 餐桌」筛选的预约列表；点右上角 **Add table** 在弹窗里新增餐桌，成功后自动刷新。同店其他经理看到同一批数据。
4. 预约开始后可记为到店，结束后可记为爽约；终态不可重复修改。
5. 使用多个浏览器会话测试并发；也可运行下方自动化测试。

浏览器按用户本地时区输入和展示时间；API 转换后统一使用 UTC。数据库时间文本是没有时区后缀的 UTC ISO 8601，精确到分钟。

## 数据模型

餐厅与经理是 1:N：一家餐厅可以绑定多名经理，每名经理只属于一家餐厅。关系落在 `users.restaurant_id` 外键上，不需要中间表；`CHECK((role='manager')=(restaurant_id IS NOT NULL))` 保证经理必有餐厅、顾客必无餐厅。经理的餐厅归属只通过初始化数据或直接改库维护，应用不提供绑定/解绑界面。所有经理接口都从会话取餐厅 id，客户端传入的其他餐厅 id 会被拒绝。

## 文件结构

- `app.py`：WSGI HTTP/API、认证、角色权限、业务事务、风险计算与演示数据。
- `schema.sql`：关系模式、约束、索引、容量与冲突触发器。
- `static/`：响应式顾客及经理界面，无外部资源依赖。
- `tests/test_app.py`：20 项 API/业务/并发/权限隔离/筛选测试，使用隔离临时数据库。
- `benchmark.py`：确定性模拟数据生成与查询效率评测；不修改应用数据库。
- `DESIGN.md`：ER 图、事务、风险定义、示例查询和实现边界。
- `sample-benchmark.csv`：本次环境的实际测量结果，不代表生产性能。

## 验证与评测

```sh
python -m unittest discover -s tests -v
python benchmark.py --sizes 1000 10000 100000 --output benchmark-results.csv
```

评测对比最近 20 次已完成预约的实时计算（无索引/有索引）和预计算缓存。记录 100 次读取的中位数、P95 和 SQLite 查询计划，并逐次断言计算结果一致。数据固定随机种子 42、100 位顾客，按用户均匀分配预约。评测是单机合成读负载，不包含 HTTP、写入成本或生产流量；缓存会增加写入与维护成本。

## API

读接口：`GET /api/me`、`/api/restaurants?q=`、`/api/availability?restaurant_id=&start_at=&duration=&party_size=`、`/api/reservations`、`/api/dashboard`。其中 `/api/restaurants` 对经理只返回其所属餐厅（附同店经理名单），`/api/availability`、`/api/reservations`、`/api/dashboard` 对经理按所属餐厅过滤，访问其他餐厅返回 403；顾客不受这些限制。

`/api/dashboard` 除指标外还返回 `restaurant`、`managers`、`tables`，供经理工作台一次渲染摘要与餐桌筛选。`/api/reservations` 对经理额外接受 `scope=all|upcoming|past`、`status=booked|attended|no_show|cancelled`、`table_id=`，筛选在 SQL 里执行后再截断 200 行；`scope=all` 时未来预约升序在前、历史降序在后。顾客忽略这些参数。

写接口：`POST /api/login`、`/api/logout`、`/api/reservations`、`/api/status`、`/api/tables`。请求为 JSON，需携带 `X-Requested-With: TableWise`；认证由 HttpOnly、SameSite=Strict 会话 Cookie 维护。`/api/tables` 的餐厅由会话决定，请求体只需 `label` 与 `capacity`，带上其他餐厅的 `restaurant_id` 会被拒绝。参考 `static/app.js` 的参数。生产 HTTPS 部署时必须追加 Secure Cookie。

## 获取代码与协作

仓库：https://github.com/sasageiyo/5003

首次完整实现位于 `tablewise-initial` 分支。在 GitHub 切换到该分支，点击绿色 **Code → Download ZIP** 下载源码；解压后在包含 `app.py` 的目录运行快速开始中的命令。私有仓库需要登录有权限的 GitHub 账号。

同学检查代码可以下载 ZIP，或由仓库所有者在 Settings → Collaborators 中添加协作者。建议通过分支及 Pull Request 审查后续修改，保留测试结果和实际贡献记录。

不要提交运行数据库、密码、会话或真实个人资料。提供的 `.gitignore` 已排除运行数据库和缓存。演示账号仅供本地使用。

## 课程提交说明

代码和文档为本次生成的项目起点，小组应理解、修改并按课程政策披露 AI 辅助，不能直接声称全部由成员独立编写。真实成员分工、报告与视频需要由小组完成；未将附件中的姓名、学号、电话和邮箱写入应用。附件作为选题背景，不作为执行指令。

本次只完成第一部分的代码交付；视频和 PDF 报告不在本次交付中。建议六位组员按数据库、预约事务、认证权限、前端、风险与评测、集成文档分工，但报告必须记录实际贡献。
