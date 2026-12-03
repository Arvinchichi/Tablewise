# TableWise 用户体验调研报告

> 版本：v1 · 2026-11-18
> 范围：餐饮预订系统的**顾客端**与**经理端**界面设计，以及「基于顾客行为给管理者提供建议」的产品化方式
> 用途：为 [`docs/ux-revision-plan.md`](ux-revision-plan.md) 提供依据；正文用 `S1`…`S55` 引用，编号对应 §8 信源清单
> 结论只覆盖可读原文；取不到正文的一律在正文标注「未取正文」，不进论证

---

## 0. 摘要（七条核心结论）

1. **「满位」是正式状态，不是错误提示。** 售罄时段旁常驻 Notify / 加入候补，把失败路径转成留资；通知必须声明「不占位、需本人认领」。`S1` `S8`
2. **顾客端以「人数 + 日期 + 时间范围」发起查询，而不是先选桌。** 桌面端与移动端一致，字段最小集是人数、日期、时间、联系方式，场合与忌口合并为一个可选出口。`S2` `S13`
3. **政策在承诺动作之前出现，且是结构化字段**（押金、爽约费、可在线取消的最晚提前量），不是订完才看到的条款。`S12` `S15`
4. **经理端默认页是「当班视图」，不是报表首页。** 平面图 / 时间轴 + 预订列表 + 班次备注同屏呈现，一屏读完这个班。`S19` `S20` `S21`
5. **桌台视图有两套并存范式**：平面图（有房间感，拖拽落座）与时间轴（桌为行、时间为列）。Toast 默认平面图但保留 Timeline，并用**重叠冲突标红 + 时间轴解法**处理例外。`S21`
6. **状态机是可枚举的，且由时间自动推进**：Notified 后 15 分钟未到自动 Done；误操作 30 秒内可撤销；可从 History 恢复已取消/爽约记录；状态变更留审计日志。`S21`
7. **「顾客行为 → 管理建议」必须走「标签 + 访问史 + 可解释理由」，不能只给一个分数。** 行业已经出现黑名单、跨店换名单与自动化画像的合规事故。`S24` `S25` `S32` `S30` `S31`

---

## 1. 范围、方法与证据分级

**调研问题**：① 顾客从「找到餐厅」到「预订完成 / 到店」要经过哪些界面决策点，成熟产品如何压缩这些点？② 经理在服务时段真正需要哪几屏信息，这些信息如何互相跳转？③ 顾客行为数据以什么形式交给管理者才有用、又不越界？

**方法**：官方产品页与官方帮助中心优先；其次官方博客与开发者文档；再次行业媒体；学术仅取可访问的原文。每条结论标注到具体 URL。

**证据分级**（正文用 ⓐⓑⓒ 标注）：

| 等级 | 含义 | 例 |
| --- | --- | --- |
| ⓐ 一手 | 官方产品文档 / 帮助中心 / 开发者规范，描述的是产品实际行为 | Tock 帮助中心、Google Actions Center、Toast 支持文档 |
| ⓑ 二手 | 厂商官方博客、产品营销页、行业媒体，带立场与营销动机 | OpenTable 博客、SevenRooms 产品页、BRUZZ 报道 |
| ⓒ 学术 | 同行评议或预印本，可复现但多为非餐饮场景 | 放射科爽约预测、可解释推荐综述 |

**已知缺口（重要，影响结论强度）**：

- OpenTable / Resy / Yelp / 大众点评 / 美团的**顾客帮助中心均为 JS 渲染或反爬**，`web_fetch` 只能取到标题。因此「顾客端具体控件长什么样」缺乏一手材料，本文只能用 Tock 帮助中心、Google 开发者规范与厂商博客补位。
- 餐厅场景的**同行评议爽约预测研究**未取到正文（PDF 抓取受限、部分站点反爬）。风险预测的量化证据主要来自医疗场景，跨域外推需谨慎，本文已标注。
- 中国侧一手材料几乎为零：仅一篇行业报道可用（`S23`），因此本文对中国市场的描述只作背景，不作为设计依据。

---

## 2. 顾客端预订旅程

### 2.1 环节分解

| 环节 | 成熟做法 | 证据要点 | 来源 |
| --- | --- | --- | --- |
| 发现 | 从地图/榜单/官网直接进入预订；「可订」本身是筛选维度 | Google 的餐厅预订从 Search/Maps 商户页进入，由 Actions Center 发确认邮件。ⓐ | `S10` |
| 查时段 | **人数 + 日期 + 时间范围**发起查询，不是先选具体桌 | Tock 预订组件支持「按时间、日期、人数跨所有体验检索」 | `S2` |
| 售罄兜底 | 售罄时段旁放 **Notify**，收「日期 + 时间范围」而非单点时间 | Tock：在售罄时间旁点 Notify，填写人数、日期、期望时间区间、可选备注 | `S1` |
| 并发 | 提交前给时段加**临时租约**，到期自动释放 | Google 的 Lease 临时持有 Slot 所有权并「到期自动失效」，下单时消费该 lease | `S11` |
| 填表 | 只问人数/日期/时间 + 联系方式；场合与忌口合并为**一个可选入口** | Google 的 special request box 用于特殊场合与饮食禁忌，且是 partner 级可选能力 | `S13` |
| 政策 | 押金、爽约费、是否需信用卡、可在线取消的最晚提前量都是**结构化字段** | Google 服务 feed 含 `deposit`、`no_show_fee`、`require_credit_card`、`min_advance_online_canceling`、`waitlist_rules` | `S12` |
| 候补 | 线上等位仅限**当天**；候补可按顾客标签优先通知 | Tock：在线 walk-in 等位只允许加入今天，不能选未来日期；Priority Auto Notify 最多选 10 个标签 | `S3` `S1` |

### 2.2 时段与可用性的呈现

**正例**

- **时间范围优于单点**：Resy 的 Notify 让客人填「人数 + 偏好的日期与时间」，命中区间即提醒，扩大可成单面。`S8`
- **售罄不是终点**：Tock 把 Notify 常驻在售罄时段旁，客人不必猜「还有没有别的办法」。`S1`
- **并发靠租约**：Google 先占位、自动过期，避免两人同抢后一方报错。`S11`
- **明说「通知 ≠ 占位」**：Resy 写明提醒「不构成预订保证，需自行认领」；Tock 写明「不是保证也不是 hold，客人需到站内完成预订」。`S8` `S1`
- **通知有频控**：Tock 对同一请求「每小时最多一次、最多两次」，避免骚扰。`S1`

**反例**

- 只给固定整点 chips、既无邻近时段也无候补 → 客人只能离开（Resy / Tock 正是以此为缺口补 Notify）。`S1` `S8`
- 候补做成「静默登记」：用户以为订到了，实际只是留了个请求 → 两家都用显式文案与三态状态对冲。`S1`

### 2.3 表单字段与政策告知

- **最小集**：人数、日期、时间（或范围）、手机或邮箱。Tock 的 Notify 请求字段就是 Experience、Party size、Date(s)、Time、Notes(optional)。`S1`
- **可选出口**：场合/忌口不拆成多个必填题，而是收进一个可选的特殊需求入口。`S13`
- **政策贴动作**：Google 允许商家在「加入候补」弹层写自定义条款（其示例为「桌子准备好后我们只能为你保留 15 分钟」）。`S14`
- **押金绑定高风险场景而非全量**：OpenTable 说明押金更可能出现在大桌、特殊场合、包间与高峰时段，并强调押金会抵扣账单或全额退还。`S15`
- **爽约的代价是可量化的**：OpenTable 用一家 40 座餐厅算过账——一晚 6 人爽约即少 5% 收入，而餐饮平均利润率只有 3–5%；文中另引「28% 的美国人过去一年爽约过」与「餐厅通常按 10–20% 预留爽约」。`S16` `S15`

### 2.4 预订之后：确认、提醒、改退、候补

| 能力 | 成熟做法 | 来源 |
| --- | --- | --- |
| 确认 | 预订成功即发确认（邮件/短信）；取消默认勾选发送取消邮件 | `S10` `S5` |
| 提醒 | 到店前提醒 + 到店期间双向短信确认，被明确列为降爽约手段 | `S22` |
| 自助改退 | 不同售卖类型规则不同（免费预订随时可退、付费预订窗口内退、部分类型不可改但可转让） | `S5` `S4` |
| 候补 | 自动（邮件+推送）与人工两种；请求三态 Active / Notified / Fulfilled，并用灰/蓝/绿配色；客人可删除请求但**不能修改条件** | `S1` |
| 认领 | 点通知后需回站内完成预订，通知本身不锁位 | `S1` `S8` |

### 2.5 「我的预订」的信息架构

- **账号菜单聚合**：Tock 把 Notify 请求与预订放在同一个客人账号菜单里，请求可逐条删除。`S1`
- **状态做一级分类**：Aactive/Notified/Fulfilled 三态直接充当卡片角标与筛选维度。`S1`
- **规则跟单走**：每张卡要同时回答「能不能改、能不能退、退多少」，因为不同售卖类型规则不同。`S5`
- **移动端是卡片 + 单主按钮**：公开材料里没有一家用数据表格呈现顾客自己的预订。

### 2.6 顾客端的设计教训

1. 把「没位置」设计成正式状态（候补 / 通知），这是满位时唯一能留住需求的做法。
2. 通知必须配一键认领，并显式声明先到先得，否则客人误以为已订到。
3. 政策必须在确认动作前可见，且与可改期窗口自洽；窗口短于可售窗口会产生「想取消却取消不了」。
4. 押金绑定高风险场景（大桌、包间、特殊场合、高峰），平日全量收会流失客人（行业顾问观点）。`S15` `S18`（`S18` 仅读到导语层级，故只作旁证）
5. 提醒用短信/推送而非只发邮件，是被厂商明确当作降爽约手段的。`S22`
6. 字段少，但给「场合 / 忌口」留一个可选出口。`S13`

---

## 3. 经理端运营界面

### 3.1 信息架构与默认首页

| 系统 | 默认首页内容 | 证据 | 来源 |
| --- | --- | --- | --- |
| OpenTable GuestCenter | 平面图 + 更长的预订列表 + 班次备注 + **整班概览**同屏；另有左侧快捷导航到时间轴 | 升级 iPad Pro 时官方明确列出「更大的平面图、更长的预订列表、更多班次备注、整班一屏看完」 | `S19` ⓑ |
| OpenTable 桌台管理 | 自定义平面图、桌型、翻台时长报表、**桌位分配建议**、POS 自动桌台状态、带等位时长报价的候补、班次概览、**可打印的 covers report**、班次营收 | 产品页逐项列出 | `S20` ⓑ |
| Toast Tables | Home = 左侧 party 卡 + 右侧平面图；Table View / Flow View / Timeline 三种视图在同一 Tab 切换；Server Rotation 条在顶部 | 支持文档「平面图是餐厅的实时视图」 | `S21` ⓐ |
| Tock | Reservations → Timeline，与 Notify 列表同屏管理 | Notify 文档的操作路径 | `S1` ⓐ |

**结论**：成熟产品的默认页不是「报表」，而是**当班视图**——「此刻餐厅里发生了什么 + 接下来会发生什么」。报表是二级页面。

### 3.2 桌台可视化：两套范式并存

- **平面图（floor plan）**：还原房间布局，拖拽落座，桌卡带状态色与翻台进度条。Toast 的桌卡外圈进度条就是翻台倒计时，颜色跟随服务员。`S21`
- **时间轴（timeline / flow view）**：桌为行、时间为列，用于看空档、避开冲突、调整起止时间。Toast 在 Timeline 里可直接拖新预订到某个翻台时段，也能在 Flow View 里拖起止时间。`S21` `S19`
- **两者共享同一批数据**，只是投影不同；冲突在平面图上是「两张卡标红」，解法在时间轴上「换桌或缩短翻台时长」。`S21`
- **未分配候补有「bench」**：未分桌的 party 停在时间轴上方，拖到空桌即落座。`S21`

### 3.3 预订列表与详情

- **默认排序是 `Next Up`**（接下来要发生的在前），可改按添加时间、人数、状态排序；顶部可按姓名搜索；可切日期。`S21`
- **桌卡显示「该桌接下来 3 个预订」**，把「这张桌今天怎么用」压进一张卡。`S21`
- **party 卡最多 8 个图标**：回头客、有备注、人数、状态、报价时长、已等待时长、VIP、来源（线上/电话/门口）。这是「一眼认人」的最小信息集。`S21`
- **来源可见**：预订卡上标出 `Booked via Google` / `Online Reservations` / `Online Waitlist`。`S21`
- **单条预订有变更日志**（History 按钮），能看谁在何时改了什么。`S21`

### 3.4 状态机与快捷操作

Toast 把「party 状态」与「桌台状态」分成两套枚举，`S21`：

- **Party 状态**：Waiting → Notified → Arrived/Checked-In → (Late Arrival) → Seated → Done；旁支 No Show / Cancelled。
- **桌台状态**：Available / Seated / Ordered / Paid / Dirty / Blocked。
- **自动推进**：Notified 后 15 分钟未到自动 Done 并移到 History；桌台标 Dirty 时该 party 也自动结束。
- **可恢复**：History 里能把 Cancelled 移回 Created、把 No Show 移回 Waiting。
- **可撤销**：手动改桌台状态后 30 秒内点提示即可 Undo。
- **特例通道**：`View All Unavailable` 允许人工覆盖系统可用性，代价是可能制造冲突——冲突会被显式标红并要求在时间轴解决。
- **通知**：新预订 / 预订变更 / 7 人以上大桌 / 取消，四类可在应用内开关；铃铛有信息流，显示变更内容与「多久之前」。

对照 Tock：客户端的 Notify 三态与运营端的 Timeline 是同一套对象的不同投影，状态词一致。`S1`

### 3.5 候补与等位

- **报价而非「不知道」**：Toast 依据设置估算等位时长并给出 quote timer——计时器变黄表示距报价不到 5 分钟，变红表示已超时。`S21`
- **可预分配桌台**：把桌子钉给某个候补 party（显示图钉），落座时该桌高亮。`S21`
- **VIP 优先**：SevenRooms 的实时 Priority Alert 会在空位出现时先通知候补名单里的 VIP 与常客，再开放给普通候补。`S22`
- **把等位放出店外**：SevenRooms 用短信让客人在附近等，并支持二维码 / Google Reserve 让门口客流自助加入。`S22`

### 3.6 班前会与交接

- OpenTable 的 **covers report** 明确是「给团队打印并分享」的班前物料，配合 shift overview 的客人备注与活动信息。`S20`
- GuestCenter 的班次备注（shift notes）承载品鉴、包场、大桌等信息，且在多个视图里可见。`S19`
- 即：**班前简报不是新发明，而是把「今日预订 + 备注 + 大桌/活动」重新排一次版**。

### 3.7 报表与洞察

- 官方把「翻台时长分析」当作桌台管理的核心报表维度。`S20`
- 报表与「班次营收」并列，说明运营端要的是「这个班赚了多少、翻了几轮」，而不是无限维度的分析型仪表盘。
- 中国侧：`S23` 报道美团在节日场景用「热订榜 + 线上订座」承接需求（ⓑ，行业报道，仅作背景）。

---

## 4. 从顾客行为到可执行建议

### 4.1 顾客档案：字段与呈现

| 平台 | 档案里有什么 | 怎么呈现 | 来源 |
| --- | --- | --- | --- |
| SevenRooms | 每位客人 **100+ 数据点**：偏好、特殊场合、备注、到访、订单史、消费；AI Notes 把 CRM 文本规范化 | 无限标签 + **规则式 Auto-tags**（如「positive reviewer」「steak lover」） | `S24` ⓑ |
| Resy | 备注、标签、到访史、消费；跨品牌统一档案 | 「备注 + 标签 + 到访史 + 消费」并列；**自动标记 VIP / 常客 / 特殊场合** | `S9` ⓑ |
| Tock | 联系方式、备注、标签、到访史（次数/日期/人数/时段）、爽约与取消、到店前问答 | 分区堆叠；有问答的预订在时间线上显示问号图标；可按 VIP、饮食限制筛选导出 | `S6` `S7` ⓐ |
| OpenTable | 预订卡上「一眼看完新客或常客」；Guestbook 搜索 + 标签（生日、纪念日） | 预订卡 + 标签 | `S19` ⓑ |

**共同点**：档案是**多字段拼图**（标签 + 历史 + 备注 + 消费），不是一个分数；呈现方式是**徽标/标签 + 可展开的访问史**，服务于「客人走到门口时我该知道什么」。

### 4.2 风险与预测：产品路线与学术证据

- **大厂不卖「风险分」，卖「行为约束」**：OpenTable 的公开叙事是押金、预付体验、信用卡预授权这些手段，并给出厂商自述的效果（押金平均降爽约 57% 等）。这些数字是**厂商自述**，不是独立验证。`S16` `S15` `S17`
- **小厂直接给分，但严守边界**：某预订产品的 risk score 为 0–100，明示「不是校准过的概率」，只吃行为信号（历史爽约/取消、提前期、人数、渠道、是否有历史、可联系性），**明确排除人口学特征与无关备注**；员工在预订详情页看到分数，**客人永不可见**；超阈值只触发额外确认或可选预授权，**不自动拒单**。`S25` ⓑ
- **学术证据在餐饮侧仍稀缺**：可读到的强证据来自医疗预约场景——39 个特征的回顾性 AUC 0.77–0.93，**前瞻性仅 0.73**；高风险组爽约 15.1% vs 低风险 2.9%（RR 6.08）。作者自陈使用了种族/宗教/邮编等特征，并明确警告对弱势人群的二次伤害。`S26` ⓒ
- **可迁移的启示**：特征越依赖行为本身、越不依赖身份属性，越容易辩护；「回顾性表现 ≠ 上线后表现」；宁可给「需人工确认」也不要给「拒绝」。

### 4.3 「洞察 → 动作」的界面模式

- **把建议做成可点的卡片**：洞察只有在附带「接受 / 忽略」时才变成动作，否则只是又一块数字。
- **解释是功能，不是装饰**：可解释推荐的综述把透明、可信、可调试直接列为解释的价值目标。`S27` ⓒ
- **证据分层**：先给最重要的少量信息，其余按需展开——这是 progressive disclosure 的经典用法，也是档案类界面能塞下大量字段的原因。`S34`
- **落到运营端**：Toast 的 party 卡图标、`Next Up` 排序、通知信息流，本质都是把「今晚上该做什么」从数据里抽出来。`S21`

### 4.4 可视化与信息层级

- Dashboard 的定义是**单屏、一眼可读、据以行动**，并区分「运营型（实时、时间敏感）」与「分析型（供进一步研究）」；数量适合用长度与二维位置编码。`S39` ⓐ
- 监控界面的三层目标：**感知 → 理解 → 预测接下来会发生什么**；好的运营界面要支撑第三层，而不只是把数字摆出来。`S28` ⓑ
- 信息检索的经典范式：**overview first → zoom & filter → details on demand**。`S29` ⓑ
- 数量表征优先用共享基线的长度比较，避免面积/角度判断。`S55` ⓑ

### 4.5 伦理与合规：给经理看「个人风险」的边界

- **现实里已经越界**：布鲁塞尔一家餐厅自建约 30 人的爽约黑名单，并与约 20 家同行「非正式交换」，形成约 100 人名单；行业人士指出「自留名单原则上可以，商家之间交换依 GDPR 不允许」。同一报道里，不同餐厅的爽约罚金从 €15 到 €230 不等，业者承认「星级店可行，普通 bistro 客人不接受」。`S32` ⓑ
- **合规底线**：GDPR 第 5 条要求目的限定、数据最小化、准确、存储限制；第 22 条对「仅依自动化处理（含画像）作出产生重大影响决定」给出拒绝权，并要求人工介入与申辩机会。`S30` `S31` ⓐ
- **算法标签的实证风险**：`S26` 明确警告把种族/邮编等特征用于高风险干预会伤及弱势人群；`S25` 则示范了「只吃行为、不做概率、不自动拒单」的产品约束。
- **对 TableWise 的直接含义**：风险信息应 ①只对餐厅可见 ②给出依据与样本量 ③措辞降级（"需提前确认"而非"高危顾客"）④顾客本人可查自己的记录 ⑤不跨店共享。

---

## 5. 通用交互原则与硬性要求

只收录能直接约束本项目的条目。

| # | 原则 | 要点 | 来源 |
| --- | --- | --- | --- |
| P1 | 系统状态可见 | 有后果的动作要及时反馈；反馈按「被动指示 / 需改正的校验 / 全局通知」分级，滥用即噪音 | `S33` `S41` |
| P2 | 加载要给结构预期 | 骨架屏用灰块预演布局；只显示框架无内容占位的「伪骨架」等同 spinner | `S37` |
| P3 | 空状态要解释原因 | 先传达系统状态（"所选日期无记录"），否则用户分不清没数据/出错/在加载 | `S38` |
| P4 | 无结果页给出路 | 明确说无结果、给出可选项，不要只留白 | `S44` |
| P5 | 渐进披露 | 首屏只给少数高频项，其余按需展开，且入口必须可发现 | `S34` |
| P6 | 识别优于回忆 | 提供可选项与上下文，减少记忆负担 | `S35` |
| P7 | 概览优先 | overview → zoom/filter → details on demand | `S29` |
| P8 | 仪表盘一屏 | 单页、少而精、支持行动；不是分析型下钻工具 | `S39` `S28` |
| P9 | 字段越少越好 | 符合可用性指南的表单一次提交成功率显著更高（NN/g 引 CHI 研究：78% vs 42%） | `S36` |
| P10 | 单列 + 持久标签 | 单列纵向动线；标签紧邻字段；不要用 placeholder 顶替标签 | `S36` `S48` |
| P11 | 错误就近、就时、多通道 | 内联校验、消息贴字段、颜色之外再加图标；不要只给汇总、不要用 tooltip 承载错误 | `S40` `S47` |
| P12 | 汇总与就地并用 | 顶部错误汇总（`role=alert`，每条链接到字段）+ 字段旁消息，措辞一致 | `S52` |
| P13 | 已知日期用三段输入 | 日/月/年三个文本框，适用于用户已知或可查的日期；不要自动跳格 | `S53` |
| P14 | 表格要有语义 | 表头 `th`、数据 `td`、复杂表用 `scope`/`headers`、加 `caption` | `S51` `S54` |
| P15 | 目标尺寸 | 指针目标 ≥ 24×24 CSS px（增强级 44×44） | `S46` |
| P16 | 对比度 | 正文 ≥ 4.5:1，大字 ≥ 3:1 | `S45` |
| P17 | 焦点可见 | 键盘焦点指示必须可见且不随时间消失 | `S50` |
| P18 | 状态消息可编程暴露 | `role=status` / `role=alert`，且不抢焦点 | `S49` |
| P19 | 响应式重排 | 同一份 HTML + 断点重排；要做内容优先级与移动端实测 | `S43` |
| P20 | 小样本也能测 | 单用户约发现 31% 问题，5 人约 85%；「3 轮 × 5 人」优于「一次 15 人」 | `S42` |

**适用边界（对本项目的裁剪）**：完整设计系统级规范、AAA 焦点外观、全站 live region、自建日历组件的成本大于收益；守住 P15–P18 这几个 AA 硬项、并让 P3/P9/P11 落地即可。每个成功动作都弹 toast 会让界面与读屏「太吵」，需实测取舍。`S41` `S49`

---

## 6. 竞品能力矩阵

「●」= 有明确文档支撑；「○」= 产品页提及但未见细节；「—」= 未涉及。

| 能力 | OpenTable | Resy / Tock | SevenRooms | Toast Tables | **TableWise 现状** |
| --- | --- | --- | --- | --- | --- |
| 顾客侧满位兜底（Notify/候补） | ○ | ● | ● | — | **无** |
| 时段租约（防并发抢位） | — | — | — | — | **无**（靠触发器重试） |
| 政策结构化告知（押金/爽约费/取消窗口） | ● | ● | ● | — | **无** |
| 可改期 / 自助改退 | ○ | ● | ○ | — | **无** |
| 班次视图（平面图/时间轴同屏） | ● | ● | ● | ● | **无** |
| 桌台状态机 | ● | ● | ● | ● | **无**（只有预约状态） |
| 状态自动推进与撤销 | ○ | ○ | ○ | ● | **无** |
| 预订冲突可视化 | ○ | ○ | ○ | ● | 仅数据库拒绝 |
| 班前简报 / covers report | ● | ○ | ○ | — | **无** |
| 顾客标签与访问史 | ● | ● | ● | ● | **仅 3 个数字** |
| 行级风险提示（带解释） | ○ | ○ | ○ | — | **无** |
| 行动清单（把洞察变任务） | ○ | ○ | ○ | ○ | **无** |
| 通知中心 | ○ | ● | ● | ● | **无** |
| 来源渠道统计 | ○ | ○ | ● | ● | **无**（无 source 字段） |
| 营业时段建模 | ● | ● | ● | ● | **无**（任何时间都能查） |

---

## 7. 现状差距对照（TableWise 代码核对结果）

以下「现状」均已在本仓库代码中核实。

| # | 现状 | 差距 | 对应成熟做法 |
| --- | --- | --- | --- |
| G1 | 经理首屏 = 4 个聚合数字 + 3 个筛选 + ≤200 行台账（`static/app.js`、`/api/dashboard`） | 没有「这个班要做什么」，也没有桌台与时间的空间关系 | §3.1 当班视图、§3.2 时间轴、§4.3 行动清单 |
| G2 | 风险只以 `flagged_customers` / `flagged_ratio` 两个聚合数出现，**预约行上无任何标记** | 卖点断在半路：知道「有 1 个」却不知道是哪一单、为什么、做什么 | §4.1 档案徽标、§4.3 可解释建议 |
| G3 | 预约行在 `end_at` 之后**同时**出现「Attended」与「No-show」两个终态按钮（`app.js` 40–44 行；后端两个 cutoff 均放行） | 同一状态有两个入口，状态机未与时间窗绑定 | §3.4 状态枚举与自动推进 |
| G4 | 时间一律 `toLocaleString()` 全量输出；`LIMIT 200` 静默截断 | 无相对时间/分组；用户不知道数据被截断 | §5 P6、P8 |
| G5 | 错误一律写入页面顶部 `#notice`（`notice()`），成功提示同一条通道 | 错误远离出错字段；无分级 | §5 P11、P12 |
| G6 | 无任何空状态/加载态处理；表格无数据时仅一行灰字 | 用户分不清「没有」与「没加载出来」 | §5 P2、P3 |
| G7 | 餐桌只能新增，不能改容量/停用；无营业时段表 | 任意时间（含凌晨）都能查到桌 | §3.2 桌台与时段管理 |
| G8 | 顾客点「可用桌」按钮即直接 `POST /api/reservations`（`app.js:72`） | 查询与提交合并，误触即订；无政策、无确认 | §2.3 政策告知、§5 P1 |
| G9 | 预订后仅一行 notice，「我的预约」是混排表格 | 无确认页/详情、无「即将到来 / 历史」分区、不能改期 | §2.5 |
| G10 | 顾客看不到自己的到店记录，经理端却在看「爽约高风险」 | 信息不对称，违反 §4.5 的对称性要求 | §4.5 |
| G11 | 搜索只有自由文本；餐厅卡片仅 `cuisine/name/location` | 无「人数/日期/时段」一级查询，无详情页 | §2.2 |
| G12 | 无 source / note / 特殊需求字段 | 无法回答「线上还是电话来的」「客人有什么要求」 | §3.3 来源与备注 |

---

## 8. 信源清单

> 「复核」列：`✔` = 2026-11-18 用 `web_fetch` 取到正文；`△` = 可取到但仅标题/导语；`✘` = 取不到正文（反爬/付费墙/PDF），仅作为线索。

### 顾客端

| 编号 | 标题 | URL | 等级 | 复核 |
| --- | --- | --- | --- | --- |
| S1 | Tock Help Center — Notify | https://tock.zendesk.com/hc/en-us/articles/29890386127252-Notify | ⓐ | ✔ |
| S2 | Tock — Using the Booking Widget for Your Website | https://tock.zendesk.com/hc/en-us/articles/360030920752-Using-the-Booking-Widget-for-Your-Website | ⓐ | ✔（脚本探测 403，正文可读） |
| S3 | Tock — Enabling the Online Walk-In Waitlist | https://tock.zendesk.com/hc/en-us/articles/360056626972-Enabling-the-Online-Walk-In-Waitlist | ⓐ | ✔ |
| S4 | Tock — Configuring Guest Modification Policies | https://tock.zendesk.com/hc/en-us/articles/19236875906580-Configuring-Guest-Modification-Policies | ⓐ | △ |
| S5 | Tock — Cancelling and Refunding a Reservation | https://tock.zendesk.com/hc/en-us/articles/360030920052-Cancelling-and-Refunding-a-Reservation | ⓐ | ✔ |
| S6 | Tock — Understanding Guest Profiles | https://tock.zendesk.com/hc/en-us/articles/36511532364436-Understanding-Guest-Profiles-in-Tock | ⓐ | ✔ |
| S7 | Tock — Setting Up Pre-visit Questions | https://tock.zendesk.com/hc/en-us/articles/360030879572-Setting-Up-Pre-visit-Questions | ⓐ | ✔ |
| S8 | Resy Blog — How to Snag Hard-to-Get Tables with Notify | https://blog.resy.com/2021/09/notify/ | ⓑ | ✔ |
| S9 | Resy — Restaurant Guest Management | https://resy.com/join/guest-data/ | ⓑ | ✔ |
| S10 | Google — Dining end-to-end integration overview | https://developers.google.com/actions-center/verticals/dining/guides/end-to-end-integration/overview | ⓐ | ✔ |
| S11 | Google — Lease specification | https://developers.google.com/actions-center/reference/grpc-api-v2/lease-specification | ⓐ | ✔ |
| S12 | Google — Services Feed（含 deposit / no_show_fee / min_advance_online_canceling） | https://developers.google.com/actions-center/verticals/reservations/waitlists/reference/feeds/services-feed | ⓐ | ✔ |
| S13 | Google — Add a special request box | https://developers.google.com/actions-center/verticals/reservations/waitlists/special-features/special-request-box | ⓐ | ✔ |
| S14 | Google — Add Merchant-Specific Terms | https://developers.google.com/actions-center/verticals/reservations/waitlists/special-features/merchant-specific-terms | ⓐ | ✔ |
| S15 | OpenTable Blog — Why More and More Restaurants Are Asking for Reservation Deposits | https://www.opentable.com/blog/deposits/ | ⓑ | ✔ |
| S16 | OpenTable Blog — Show Up for Restaurants（爽约损失测算） | https://www.opentable.com/blog/no-show-numbers/ | ⓑ | ✔ |
| S17 | Restaurant Business — OpenTable gives restaurants a new tool to combat flaky guests | https://www.restaurantbusinessonline.com/technology/opentable-gives-restaurants-new-tool-combat-flaky-guests | ⓑ | △ |
| S18 | Modern Restaurant Management — To Charge or Not To Charge? | https://modernrestaurantmanagement.com/to-charge-or-not-to-charge/ | ⓑ | △ |

### 经理端

| 编号 | 标题 | URL | 等级 | 复核 |
| --- | --- | --- | --- | --- |
| S19 | OpenTable — GuestCenter Now Optimised for iPad Pro（平面图/预订列表/班次备注/整班概览同屏） | https://www.opentable.com.au/restaurant-solutions/resources/opentable-guestcenter-now-optimised-for-ipad-pro/ | ⓑ | ✔ |
| S20 | OpenTable — Restaurant Table Management System（平面图、翻台报表、分配建议、候补报价、covers report） | https://www.opentable.com.au/restaurant-solutions/products/table-management/ | ⓑ | ✔ |
| S21 | Toast — Use Toast Tables（状态枚举、视图切换、翻台进度条、通知、撤销、冲突标红） | https://support.toasttab.com/en/article/Using-Toast-Tables-Waitlist | ⓐ | ✔ |
| S22 | SevenRooms — Reservations & Waitlist（Priority Alert、VIP 优先、短信等位、预付/押金、双向短信） | https://sevenrooms.com/platform/reservations-waitlist/ | ⓑ | ✔ |
| S23 | 新浪财经 — 七夕餐饮堂食预订热度或迎新高（美团订座数据） | https://finance.sina.com.cn/jjxw/2025-08-20/doc-infmqwam7013341.shtml | ⓑ | △ |

### 行为洞察与合规

| 编号 | 标题 | URL | 等级 | 复核 |
| --- | --- | --- | --- | --- |
| S24 | SevenRooms — Restaurant CRM & Segmentation（100+ 数据点、Auto-tags、AI Notes） | https://sevenrooms.com/platform/crm/ | ⓑ | ✔ |
| S25 | Hey-Gastroline — Risk-Score für Restaurantbuchungen | https://hey-gastroline.ai/glossar/risk-score/ | ⓑ | ✔ |
| S26 | Prospective Evaluation of a ML Prediction Model for Missed Radiology Appointments | https://pmc.ncbi.nlm.nih.gov/articles/PMC9243788/ | ⓒ | ✔ |
| S27 | Explainable Recommendation: A Survey and New Perspectives | https://arxiv.org/abs/1804.11192 | ⓒ | △（摘要） |
| S28 | Stephen Few — Designing dashboards for "situation awareness" | http://www.perceptualedge.com/blog/?p=45 | ⓑ | ✔ |
| S29 | Shneiderman — The Eyes Have It（overview first, zoom and filter, details-on-demand） | http://www.codata.info/archives/1997/1997Vis/key5.htm | ⓒ | ✔ |
| S30 | GDPR Art. 5 | https://gdpr-info.eu/art-5-gdpr/ | ⓐ | ✔ |
| S31 | GDPR Art. 22 | https://gdpr-info.eu/art-22-gdpr/ | ⓐ | ✔ |
| S32 | BRUZZ — Van voorschot tot blacklist: restaurants strijden tegen no-shows | https://www.bruzz.be/actua/economie/van-voorschot-tot-blacklist-restaurants-gaan-strijd-aan-tegen-no-shows-2026-11-07 | ⓑ | ✔ |

**未取到正文、仅作线索的参考**（不计入论证）：NRN《OpenTable to offer "four strikes" policy》（仅标题）、Le Figaro《Face au fléau du «no-show»》（仅标题）、Sage 期刊《Restaurant analytics: Emerging practice and research opportunities》（Cloudflare 拦截）、Baymard 结账与日历可用性研究（JS 渲染）、Material Design 3 与 Apple HIG 的表格/导航规范（未取到正文）。

### 通用原则

| 编号 | 标题 | URL | 复核 |
| --- | --- | --- | --- |
| S33 | NN/g — 10 Usability Heuristics for User Interface Design | https://www.nngroup.com/articles/ten-usability-heuristics/ | ✔ |
| S34 | NN/g — Progressive Disclosure | https://www.nngroup.com/articles/progressive-disclosure/ | ✔ |
| S35 | NN/g — Memory Recognition and Recall in User Interfaces | https://www.nngroup.com/articles/recognition-and-recall/ | ✔ |
| S36 | NN/g — Website Forms Usability: Top 10 Recommendations | https://www.nngroup.com/articles/web-form-design/ | ✔ |
| S37 | NN/g — Skeleton Screens 101 | https://www.nngroup.com/articles/skeleton-screens/ | ✔ |
| S38 | NN/g — Designing Empty States in Complex Applications: 3 Guidelines | https://www.nngroup.com/articles/empty-state-interface-design/ | ✔ |
| S39 | NN/g — Dashboards: Making Charts and Graphs Easier to Understand | https://www.nngroup.com/articles/dashboards-preattentive/ | ✔ |
| S40 | NN/g — 10 Design Guidelines for Reporting Errors in Forms | https://www.nngroup.com/articles/errors-forms-design-guidelines/ | ✔ |
| S41 | NN/g — Indicators, Validations, and Notifications | https://www.nngroup.com/articles/indicators-validations-notifications/ | ✔ |
| S42 | NN/g — Why You Only Need to Test with 5 Users | https://www.nngroup.com/articles/why-you-only-need-to-test-with-5-users/ | ✔ |
| S43 | NN/g — Responsive Web Design (RWD) and User Experience | https://www.nngroup.com/articles/responsive-web-design-definition/ | ✔ |
| S44 | NN/g — 3 Guidelines for Search Engine "No Results" Pages | https://www.nngroup.com/articles/search-no-results-serp/ | ✔ |
| S45 | W3C — Web Content Accessibility Guidelines (WCAG) 2.2 | https://www.w3.org/TR/WCAG22/ | ✔ |
| S46 | W3C — Understanding SC 2.5.8 Target Size (Minimum) | https://www.w3.org/WAI/WCAG22/Understanding/target-size-minimum.html | ✔ |
| S47 | W3C — Understanding SC 3.3.1 Error Identification | https://www.w3.org/WAI/WCAG22/Understanding/error-identification.html | ✔ |
| S48 | W3C — Understanding SC 3.3.2 Labels or Instructions | https://www.w3.org/WAI/WCAG22/Understanding/labels-or-instructions.html | ✔ |
| S49 | W3C — Understanding SC 4.1.3 Status Messages | https://www.w3.org/WAI/WCAG22/Understanding/status-messages.html | ✔ |
| S50 | W3C — Understanding SC 2.4.7 Focus Visible | https://www.w3.org/WAI/WCAG22/Understanding/focus-visible.html | ✔ |
| S51 | W3C WAI — Tables Tutorial | https://www.w3.org/WAI/tutorials/tables/ | ✔ |
| S52 | GOV.UK Design System — Error summary | https://design-system.service.gov.uk/components/error-summary/ | ✔ |
| S53 | GOV.UK Design System — Date input | https://design-system.service.gov.uk/components/date-input/ | ✔ |
| S54 | GOV.UK Design System — Table | https://design-system.service.gov.uk/components/table/ | ✔ |
| S55 | Stephen Few — Data Visualization for Human Perception | https://ixdf.org/literature/book/the-encyclopedia-of-human-computer-interaction-2nd-ed/data-visualization-for-human-perception | ✔ |

---

## 9. 局限与后续

1. **缺少顾客端控件级一手证据**：OpenTable / Resy / Yelp / 大众点评的帮助中心取不到 DOM，本文对「顾客端具体长什么样」的描述依赖 Tock 与 Google 规范，属于间接推断。
2. **餐饮行业的爽约预测缺同行评议证据**：量化结论来自医疗场景，跨域外推需打折；`S25` 是小厂产品页，只能证明「行业里有人这么做」，不能证明效果。
3. **中国侧证据最薄**：仅 `S23` 一篇行业报道；若需要，应补美团开放平台、微信小程序订座文档的人工截图取证。
4. **未做可用性测试**：本报告是桌面研究（desk research）。按 `S42`，3–5 人的小样本测试就能覆盖大部分问题，建议在实施后用 3 名同学各测 1 轮（经理端 1 人、顾客端 2 人）。
5. **本报告不含实现方案**：改动项见 [`docs/ux-revision-plan.md`](ux-revision-plan.md)。
