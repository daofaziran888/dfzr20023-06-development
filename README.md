# 海洋牧场监测管理平台

养殖企业登记养殖区、记录水质检测与投喂数据，追踪鱼苗投放到收获的全周期。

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
| 养殖区登记 | `aquafarm` | 养殖区 | 海域编号、养殖品种、投放密度 |
| 水质检测 | `water_test` | 水质记录 | 监测点位、pH值、溶解氧 |
| 投喂记录 | `feed_log` | 投喂批次 | 饲料类型、投喂量、投喂时间 |
| 鱼苗投放 | `fry_batch` | 鱼苗批次 | 鱼苗品种、投放数量、来源苗场 |
| 收获批次 | `harvest` | 收获批次 | 收获日期、养殖区、出塘规格 |
| 设备维护 | `equip_maint` | 养殖设备 | 设备名称、安装位置、型号 |
| 疫病防治 | `disease_ctrl` | 防治记录 | 养殖区、病症描述、用药名称 |
| 环境观测 | `env_observe` | 环境数据 | 观测日期、气温、海风等级 |
| 人员排班 | `schedule` | 值班记录 | 值班日期、值班人员、负责区域 |
| 销售合同 | `sale_contract` | 销售合同 | 合同编号、收购商、品种 |
| 船只调度 | `ship_schedule` | 作业船只 | 船名、船号、作业类型 |
| 限航复核单 | `nav_review` | 限航复核单 | 航段、监测区、浪高阈值、采样/录入/实际出航时间、许可、签出、待办 |
| 环境评估 | `env_assess` | 评估报告 | 评估日期、评估区域、评估指标 |
| 溯源链 | `trace_link` | 溯源码 | 产品批次、溯源码、养殖区 |
| 巡塘记录 | `patrol` | 巡塘日志 | 巡塘日期、巡塘区域、异常现象 |
| 饲料采购 | `feed_purchase` | 采购记录 | 采购日期、供应商、饲料类型 |
| 质量检测 | `quality` | 质检报告 | 检测日期、检测批次、检测项目 |
| 证照管理 | `certificate` | 资质证照 | 证照名称、发证机关、有效期 |
| 亲本管理 | `parent_fish` | 亲本档案 | 亲本编号、品种、来源 |
| 成本核算 | `cost_calc` | 成本科目 | 科目名称、费用类型、金额 |
| 合规检查 | `audit_check` | 检查记录 | 检查日期、检查部门、检查内容 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 限航复核单（`nav_review`）

船只调度新增的海况核对闭环，前端入口为侧边栏「限航复核单」（路由 `/nav_review`，
专用视图 `frontend/src/views/NavReviewView.vue`），后端领域逻辑在
`backend/app/services/nav_review.py`，专用路由在 `backend/app/routers/nav_review.py`，
场景种子在 `backend/app/nav_seed.py`。

### 业务口径

- 每个航段（`segment_no` + `monitor_area`）按浪高阈值（默认 **2.0m**）和既定限航标准核验出航窗口；
  浪高达到阈值且船长尚未实际出航的作业船一律不得签出，阈值按航段监测区独立判定，
  其他监测区即使平静也不能放行这一航段。
- 严格区分三个时间：观测**采样时刻** `sampled_at`、**录入时间** `recorded_at`、
  船长**实际出航时间** `actual_departure_at`（另有计划出航 `planned_departure_at`）。
- 出航依据只取「同航段、本监测区、已确认、采样不晚于出航边界（已确认出航取实际时间，否则取计划时间）」
  的最新观测；出航后的观测不能追溯充当本次派航依据，只触发返航核实。
- 签发许可前校验同船是否还有**尚未关闭的在途许可**；已确认出航的船不会因补录观测被重置为待出航，
  遇到高浪交给当班调度（种子当班调度为 `周海峰`）核实返航安排。
- **调度开航许可**（`permits`）与**船长实际签出/出航回报**（`signout_requests` +
  `departure_reports`）是两个动作；没有出航回执不得认定已出航。
- 环境观测的限航结论幂等同步到调度待办（`todos`，含负责核实人）；签出请求带
  `client_request_id`，断线重试返回原申请（`replayed=true`）；船端可把已领取的复核单
  缓存到 localStorage 并离线排队上报出航时间，联网后幂等重发。

### 题面场景（种子数据，打开页面默认选中 `XH-20261205-001`）

1. `XH-20261205-001`：19:00 计划出航；18:30 已确认浪高 2.4m；18:50 采样、18:58 录入的
   1.2m 补录仍「待确认」；签出申请 `SO-20261205-001` 待受理。页面横幅明确显示
   **「这笔签出当前不能继续」**、阻断原因与**负责核实人周海峰（当班调度）**；
   在页面确认 18:50 补录后重新受理即可走通。
2. `XH-20261205-002`：基于 17:20 的 1.2m 签发许可 `XK-20261205-002`，林船长已领取但未回报出航；
   同航段 18:10 高浪更正 2.4m 确认并联网对账后许可「已收回」，待办要求先核实船长实际出航状态；
   东监测区 0.6m 读数被明确排除在本航段判定之外。
3. `XH-20261205-003`：海丰1号 08:05 已确认出航（依据 07:30 的 0.8m），09:20 补录 2.6m
   （10:05 录入）后单据转「返航核实中」，不回退待出航；其在途许可同时拦截 `XH-20261205-004`，
   确认返航核销后新单才可签发。
4. `XH-20261205-005`：低浪正常放行链路，可用于演示签出重试与离线出航回报幂等。

### 主要接口（前缀 `/api/nav_review`）

| 方法与路径 | 作用 |
| --- | --- |
| `GET /orders` / `GET /orders/{review_no}` | 复核单列表 / 详情（详情附实时 `evaluation` 核验结论） |
| `POST /orders` | 新建复核单 |
| `POST /orders/{no}/evaluate` | 重新执行海况+在途许可+出航状态核验 |
| `POST /orders/{no}/permits` | 调度签发开航许可（核验不通过返回 `ok:false` 与原因） |
| `POST /orders/{no}/signout-requests` | 船长提交签出申请（`client_request_id` 幂等） |
| `GET /signout-requests/lookup?key=` | 断线重试后按申请号/请求ID查原申请 |
| `POST /orders/{no}/signout-requests/{req}/accept` | 调度受理签出（权威核验，受阻返回 `decision` 与负责人） |
| `POST /orders/{no}/departure-report` | 船长上报实际出航时间或「仍在港」（离线补报幂等） |
| `POST /orders/{no}/revoke-permit` / `/delay` / `/confirm-return` | 收回签出资格 / 办理延后 / 确认返航核销 |
| `POST /observations` / `POST /observations/{id}/confirm` | 登记/确认环境观测，触发同航段对账与待办同步 |
| `GET /todos` / `POST /todos/{todo_no}/complete` | 调度待办列表 / 完成待办 |
| `POST /sync` | 两端重新联网后的全量幂等对账 |

标准资源路由 `/api/nav_review`（列表/登记/`/{id}/actions`）同样可用，通用动作包括
「重新复核、签发开航许可、受理签出、收回签出资格、办理延后、确认返航核销、确认最新观测」。

### 测试

```bash
cd backend
.venv/bin/python -m unittest tests.test_nav_review -v   # 14 个场景用例
.venv/bin/python -m unittest discover -s tests            # 全量 36 个用例
cd ../frontend && npm run typecheck && npm run build
```

