# GameBuddy

GameBuddy 是一个基于 Flask 的电竞陪玩 / 陪练 / 代练预约平台 MVP，围绕课程 proposal 中的核心闭环完成了以下能力：

- 玩家搜索与筛选打手
- 结构化下单与支付 / 演示支付
- 打手接单、履约、标记完成
- 玩家确认完成、评分、投诉
- 站内聊天与自动通知
- 管理员统计面板、订单筛选、投诉处理、退款标记、用户治理

## 运行方式

1. 安装依赖

```bash
pip install -r requirements.txt
```

2. 可选：创建 `.env`

参考 `.env.example`，至少建议配置：

```env
SECRET_KEY=replace_with_a_random_secret
ADMIN_REGISTER_PASSWORD=your_admin_create_password
```

3. 启动项目

```bash
python app.py
```

4. 打开浏览器

```text
http://localhost:5000
```

## 支付说明

- 如果配置了 `STRIPE_SECRET_KEY`，下单会走 Stripe Checkout。
- 如果没有配置 Stripe，系统会自动切换到“演示支付”模式，便于课程答辩演示完整流程。

## 数据库说明

- 默认使用本地 SQLite：`data.db`
- 如果配置 `DATABASE_URL`，会自动切换到 PostgreSQL
- 项目启动时会自动补齐新字段，并迁移 `users.json` / `orders.json` 中的初始演示数据

## 当前 MVP 对应 Proposal 的实现重点

- 搜索 / 匹配：支持按游戏、段位、价格、时间筛选，并结合评分 / 完成单量 / 当前负载排序
- 订单闭环：下单 -> 待接单 -> 已接单 -> 待确认完成 -> 已完成
- 投诉处理：玩家提交投诉，管理员更新投诉状态并反馈处理结果
- 自动通知：下单、接单、完成、投诉、处理结果都会写入站内通知
- 管理后台：查看核心指标、用户管理、订单筛选、投诉与退款处理

## 课程答辩建议演示路线

1. 用玩家账号登录，进入“找打手”页面做筛选并创建订单
2. 切换打手账号，演示接单与完成服务
3. 切回玩家账号，确认完成、评分并提交投诉
4. 切换管理员账号，展示统计面板与投诉处理流程
5. 最后进入聊天与通知页面，展示事件联动
