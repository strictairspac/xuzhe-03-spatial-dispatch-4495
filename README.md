# 蒲尾河务·漂浮物打捞派船

基础设施 / 数据库 · GiST 空间近邻与候选并列裁决 · 小型纯后端服务

蒲尾河务 14 人打捞班接收巡河员标注的拦污浮标和漂浮物堆积。班长在同一调度批次为各点选船，下游船组接收派单和剩余航程。用纸图量距离会漏掉吃水限制、把同一艘船派给两个点，并在等距时漏掉剩余航程较长的船。

## 模块

1. 航区事件清单
2. 打捞船状态
3. 空间近邻试派
4. 派船与待办证据

## 核心机制

在 PostgreSQL 临时船位表上建设 point GiST。SQL 先按航区、净载、吃水和航程筛选，再由 <-> 做 KNN 检索并保留边界并列。Python 用整数距离平方、剩余航程和船号裁决，按紧急度和上报时间占用船位。

试派只排出候选船，班长确认后才落派单。确认按整批生效：占船和派单在同一个事务里提交，中途失败整批回滚，不留半批。不同批次可以同时确认；两批候选船互不相交时各自独立完成，撞上同一艘船时按行级咨询锁排队，后确认的批次对已被占用的船视作不可用，按原规则用空闲船重算。确认以批次为单位幂等：同一批次换一份试派重试也返回首次结果，不会重复发单。回船只解除本派单的占用，已回船的派单记录保留，船位可再被其他批次确认。

使用米制平面坐标和直线往返航程，适用于巡检图上的近岸预派，不计算实际航道、水流和靠泊时间。

## 启动

```bash
cp .env.example .env
docker compose up --build -d --wait
docker compose exec -T backend python -m scripts.seed_demo
```

API 网关 `http://127.0.0.1:18472`。直接后端端口为 `19472`，数据库端口为 `17972`。
查看 `/health`、`/api/profile` 和 `/openapi.json`。各端口默认仅监听本地回环地址。

| 服务 | 职责 |
|---|---|
| gateway | NGINX API 反向代理 |
| backend | Python 3.11、FastAPI、Pydantic、SQLAlchemy |
| worker | SQL 持久队列、业务执行和运行证据 |
| db | PostgreSQL 16 / 输入、任务、证据和审计 |
| redis | Worker 心跳与依赖健康 |

## 演示权限

三个账户共用本地演示密码 `Xuzhe-lab-2026`。关闭 `SEED_DEMO` 后启动时跳过演示种子。
如需接入其他客户端，使用实际配置覆盖示例签名密钥及数据库口令。

| 账户 | 能力 |
|---|---|
| `viewer@demo.local` | 读取输入、任务和下载已完成证据 |
| `operator@demo.local` | 读取并提交输入和执行任务 |
| `admin@demo.local` | 以上权限及读取审计记录 |

## 业务交班剧本

1. 访问 `http://127.0.0.1:18472/health`，确认数据库与 worker 就绪。
2. POST `/api/auth/login` 取得操作员 JWT。随后的鉴权请求使用 `Authorization: Bearer <access_token>`。
3. GET `/api/batches` 获取交班样本 ID，再 GET `/api/batches/{id}` 读取输入和校验和。
4. POST `/api/batches` 保存这次交班快照，请求示例如下。
5. POST `/api/runs` 携带 `{"input_id":"<新批次 ID>"}` 创建后台执行。
6. GET `/api/runs/{id}` 直到状态为 `succeeded`，检查证据。
7. POST `/api/dispatches/confirm` 携带 `{"batch_id":"<批次 ID>","run_id":"<试派任务 ID>"}` 确认派单。`run_id` 可省略，仅供追溯。返回 `{"created":true|false,"dispatch":{...}}`；`created` 为 `false` 表示这一批此前已确认，返回的是原结果。
8. GET `/api/dispatches/{id}` 或 `/api/dispatches/batch/{batch_id}` 读取占船与派单。POST `/api/dispatches/{id}/return` 回船，可带 `{"vessel_ids":["SKIM-01"]}` 只回部分船，省略则回整批。
9. GET `/api/runs/{id}/export` 下载 JSON。管理员可以从 `/api/audit` 查到创建、排队、完成、确认和回船记录。

```json
{
  "label": "交班验证",
  "data": {
    "nearest_limit": 1,
    "clearance_cm": 15,
    "vessels": [
      {
        "vessel_id": "SKIM-01",
        "zone": "NORTH",
        "x_m": 40,
        "y_m": 30,
        "status": "available",
        "capacity_kg": 250,
        "draft_cm": 38,
        "travel_budget_m": 240
      },
      {
        "vessel_id": "SKIM-02",
        "zone": "NORTH",
        "x_m": -30,
        "y_m": 40,
        "status": "available",
        "capacity_kg": 240,
        "draft_cm": 40,
        "travel_budget_m": 300
      },
      {
        "vessel_id": "SKIM-03",
        "zone": "NORTH",
        "x_m": 0,
        "y_m": 1,
        "status": "available",
        "capacity_kg": 160,
        "draft_cm": 25,
        "travel_budget_m": 400
      },
      {
        "vessel_id": "SKIM-04",
        "zone": "NORTH",
        "x_m": 10,
        "y_m": 0,
        "status": "available",
        "capacity_kg": 600,
        "draft_cm": 58,
        "travel_budget_m": 400
      },
      {
        "vessel_id": "SKIM-05",
        "zone": "SOUTH",
        "x_m": 3,
        "y_m": 0,
        "status": "available",
        "capacity_kg": 260,
        "draft_cm": 30,
        "travel_budget_m": 400
      },
      {
        "vessel_id": "SKIM-06",
        "zone": "NORTH",
        "x_m": 6,
        "y_m": 8,
        "status": "available",
        "capacity_kg": 260,
        "draft_cm": 30,
        "travel_budget_m": 15
      },
      {
        "vessel_id": "SKIM-07",
        "zone": "NORTH",
        "x_m": 5,
        "y_m": 0,
        "status": "maintenance",
        "capacity_kg": 300,
        "draft_cm": 30,
        "travel_budget_m": 400
      }
    ],
    "pickups": [
      {
        "pickup_id": "NET-12",
        "zone": "NORTH",
        "x_m": 5,
        "y_m": 0,
        "urgency": 2,
        "reported_minute": 420,
        "load_kg": 220,
        "depth_cm": 70
      },
      {
        "pickup_id": "BOOM-07",
        "zone": "NORTH",
        "x_m": 0,
        "y_m": 0,
        "urgency": 5,
        "reported_minute": 450,
        "load_kg": 220,
        "depth_cm": 65
      },
      {
        "pickup_id": "REED-83",
        "zone": "NORTH",
        "x_m": 0,
        "y_m": 0,
        "urgency": 2,
        "reported_minute": 433,
        "load_kg": 300,
        "depth_cm": 64
      }
    ]
  }
}
```

## 目录与配置

- `backend/src/domain/` 包含业务规格、输入、样本和机制实现。
- `backend/src/routes/`、`services/`、`repositories/` 对应接口、执行和存取。
- `backend/src/models.py` 定义用户、批次、任务、运行证据、派单（`dispatches` / `dispatch_orders`）与审计表。`dispatch_orders` 的 `reserved_vessel_id` 只在占船期间非空并加唯一约束，回船清空后派单记录仍保留。
- `backend/src/constants.py` 和 OpenAPI 定义角色与运行状态。任务状态依次为 queued、running、succeeded 或 failed。审计动作还包括 `dispatch.created` 与 `dispatch.returned`。
- `.env.example` 包含回环端口、数据库驱动、Redis 地址、JWT 与 seed 配置。可用 `DATABASE_URL`（或 `DB_HOST`）覆盖默认的 `db` 主机。
- `backend/tests/` 覆盖确认、重算、幂等、整批回滚、回船与并发派单；设置 `DATABASE_URL` 后运行 `cd backend && pytest -q tests`。
- 开发时可以用 `docker compose up -d --build backend worker` 单独迭代 Python 服务。BI 或其他下游可读取导出的 JSON。
- 停止并清除本次演示数据使用 `docker compose down -v --remove-orphans`。

## 许可证

本批项目使用 MIT License，见 LICENSE。
