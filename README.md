# 中药材种植溯源管理平台

种植户、质检员和采购商协作管理中药材从种源选育、田间管理、采收加工到流通溯源的全链条数据，确保每批药材可追溯至具体地块与农事操作。

界面使用 Vue 3 + Vite + TypeScript，服务使用 FastAPI（Python）。
两边各自独立启动，前端 dev server 已关掉自动打开页面，启动后按终端打印的地址手工打开。

## 目录结构

```text
.
├── frontend/                 Vue 3 + Vite + TypeScript 前端
│   ├── src/views/WorkbenchView.vue|tsx  全部模块共享工作台
│   ├── src/data/modules.ts              18个业务模块配置
│   ├── src/api/              统一请求封装
│   └── vite.config.ts        dev server 配置（open: false）
├── backend/                  FastAPI（Python） 后端
│   ├── app/routers/resource.py  通用查询/导出/登记/动作接口
│   ├── app/services/<key>.py    每个模块独立领域逻辑
│   ├── app/services/base.py     共享服务骨架
│   └── app/store.py          内存数据仓库与示例数据
├── .gitignore
└── docker-compose.yml
```

## 启动

### 后端

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
./run.sh
```

健康检查：`curl http://127.0.0.1:8000/api/health`

### 前端

```bash
cd frontend
npm ci
npm run dev
```

前端默认监听 `http://127.0.0.1:5173/`，dev server 不会自动打开浏览器，
需要自己访问。`/api` 由 vite 代理到后端 `http://127.0.0.1:8000`。

## 业务模块

| 模块 | 目录 | 业务对象 | 主要字段 |
| --- | --- | --- | --- |
| 种源管理 | `seed_source` | 种源档案 | 品种名称、种源产地、供应单位 |
| 地块台账 | `plot` | 种植地块 | 地块编号、面积亩数、土壤类型 |
| 农事记录 | `cultivation` | 农事台账 | 操作类型、操作日期、使用农资 |
| 农药施用 | `pesticide` | 施药记录 | 农药名称、稀释倍数、施用面积 |
| 施肥管理 | `fertilizer` | 施肥记录 | 肥料名称、施用量、施用方式 |
| 灌溉排涝 | `irrigation` | 灌溉记录 | 灌溉方式、用水量、灌溉时段 |
| 生长观测 | `growth` | 观测记录 | 观测日期、株高厘米、叶片数 |
| 采收记录 | `harvest` | 采收批次 | 采收日期、采收部位、鲜重公斤 |
| 产地加工 | `processing` | 加工记录 | 加工方法、加工日期、成品名称 |
| 质量检测 | `quality_test` | 检测报告 | 检测项目、检测标准、检测结果 |
| 仓储管理 | `warehouse` | 入库记录 | 批次编号、入库数量、仓储条件 |
| 溯源码 | `trace_code` | 溯源码 | 溯源码号、关联批次、生成日期 |
| 认证管理 | `certification` | 认证档案 | 认证类型、认证机构、发证日期 |
| 采购订单 | `purchase` | 订单 | 采购商、药材品种、订购数量 |
| 出库发运 | `shipment` | 发运单 | 发运批次、承运单位、发运日期 |
| 退货处理 | `return_order` | 退货单 | 退货原因、退货数量、申请日期 |
| 行情监测 | `price_trend` | 行情数据 | 药材品种、市场报价、报价日期 |
| 产量年报 | `annual_output` | 年报统计 | 统计年度、总产量公斤、平均亩产 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 可提库存筛选与预核回执

仓储管理新增"按样本筛选可提库存"入口，采购员用可分页的候选提货凭据定位仓储批次并直接提交所选实物：

- **按实际覆盖判断**：批次的检测报告样本必须属于本批覆盖样本；同品种、同标准而样本不同的报告不能借给别批。
- **结果快照**：每次筛选生成一份快照（结果依据），`GET /api/pickup/searches/{id}/candidates?page=&size=` 跨页共用同一次结果；之后补齐数据的批次只出现在新筛选里。
- **预核回执**：`POST /api/pickup/searches/{id}/selections` 提交所选实物后签发，仅绑定同一采购单和所选实际数量；重复采购确认返回原回执，不增加第二份提货量。
- **下达消费**：采购订单下达时校验回执有效并消费候选提货凭据，订单留下"A 批下达时仍可使用"的回执证据。
- **样本更正**：质检在质量检测页更正样本后，覆盖该样本的凭据失效、回执解除，解除通知先在途；送达采购工作台（采购订单页接收）后该笔留待重新核验。
- **重开旧候选**：`GET /api/pickup/searches/{id}/reopen` 保留原选凭据并逐项说明失效项目，不会悄悄指向下一批；其他批次只有经"另选"（`POST /api/pickup/orders/{order}/reselections`）才会进入订单。

专用接口位于 `app/routers/pickup.py`（前缀 `/api/pickup`），领域逻辑在 `app/services/pickup.py`，
提货域文档（快照/凭据/回执/通知/更正）存于同一 SQLite 库的 `pickup_docs` 表。

端到端校验（不依赖 pytest，直接用临时库跑通完整故事线）：

```bash
cd backend
.venv/bin/python tests/test_pickup_flow.py
```
