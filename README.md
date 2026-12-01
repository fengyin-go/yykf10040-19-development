# 施工作业日志台

施工员、监理和项目经理协同填报每日作业日志、核对工序验收、追踪材料进场与设备调度。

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
| 作业日志 | `daily_log` | 日志 | 施工日期、施工部位、作业内容 |
| 材料进场 | `material_in` | 材料进场 | 材料名称、规格型号、进场数量 |
| 设备调度 | `equipment` | 设备 | 设备名称、设备型号、调度时间 |
| 工序验收 | `inspection` | 工序验收 | 工序名称、验收日期、验收结果 |
| 安全检查 | `safety` | 安全检查 | 检查日期、检查部位、隐患描述 |
| 班组登记 | `worker` | 班组 | 班组名称、值班日期、出勤人数 |
| 砼浇筑记录 | `concrete` | 砼浇筑 | 浇筑部位、浇筑方量、配合比编号 |
| 钢筋验收 | `rebar` | 钢筋验收 | 验收部位、规格等级、绑扎间距 |
| 模板拆除 | `formwork` | 模板拆除 | 拆除部位、浇筑日期、养护天数 |
| 检测报告 | `test_report` | 检测报告 | 报告编号、检测项目、检测结果 |
| 变更签证 | `change_order` | 变更签证 | 变更内容、变更原因、工程量增减 |
| 气象观测 | `weather_log` | 气象观测 | 观测时间、温度读数、风速等级 |
| 余料退场 | `material_out` | 余料退场 | 材料名称、退场数量、退场原因 |
| 节点计划 | `milestone` | 节点计划 | 节点名称、计划日期、实际日期 |
| 现场影像 | `photo_log` | 现场影像 | 拍摄日期、拍摄部位、影像描述 |
| 分包管理 | `subcontractor` | 分包管理 | 分包单位、承包范围、进场日期 |
| 工器具领用 | `tooling` | 工器具 | 工具名称、规格型号、领用数量 |
| 止水节点 | `water_stop` | 止水节点 | 节点部位、止水材料、施工日期 |
| 整改记录 | `rectify` | 整改记录 | 整改事项、责任班组、整改期限 |
| 竣工移交 | `completion` | 竣工移交 | 移交项目、移交日期、接收单位 |

## 止水闭水：按区段+轮次查找、凭证据号核销

止水节点页在原有「部位文字检索」之外，新增**闭水记录查找与凭号核销**入口
（`/water_stop` 页顶部的「闭水记录查找 · 凭证据号办理工序验收」面板）：

- 查找条件为**实际区段**（如 `S4`，规范化后精确匹配，`S4` 与 `S40` 互不混同）与
  **闭水轮次**（`2` / `第二轮` 均可），证据号可空，用于旧号回查版本链。
- 闭水记录以 `区段|轮次|证据号` 组成证据链；施工员「更正」时追加新版本，旧版本置为
  `已失效` 并指向接续版本。同区同轮且仍合格的更正，就是原选中窗口可直接采用的接续结果；
  更正为不合格时验收被拦截，需施工员登记「补测」并凭新证据号再确认。
- 监理携带闭水证据号办理工序验收：后端沿证据链解析**当前有效版本**，把当时采用的试验
  整体快照写入工序验收单与核销台账（事后补记/更正/调整排序都不改历史来源）；
  同一 `区段|轮次` 只记一次核销，重复提交原样回放首次结果；处理结果同步到止水节点待办。

专用接口（业务规则均在 `app/services/water_stop.py`，路由在 `app/routers/water_stop.py`）：

| 方法与路径 | 作用 |
| --- | --- |
| `GET /api/water_stop/closures?section=S4&round=2&evidence=T22` | 按实际区段+轮次精确查找证据链（含版本链、核销状态） |
| `POST /api/water_stop/closures` | 登记闭水结果（`values` 含 区段/轮次/证据号/结论） |
| `POST /api/water_stop/closures/{id}/correct` | 对当前有效版本提交同区同轮更正，生成接续版本 |
| `POST /api/water_stop/closures/{id}/retest` | 登记补测（通常使用新证据号） |
| `GET /api/water_stop/writeoffs` | 核销台账与历史来源快照 |
| `POST /api/water_stop/acceptance` | 凭证据号（可带原选中 `closure_id` 与现有 `application_id`）办理验收核销 |
| `POST /api/inspection/closure-accept` | 同一编排的工序验收侧别名入口 |
| `POST /api/inspection/{id}/actions` `{"action":"确认闭水验收"}` | 通用动作入口，按验收单上的区段/轮次/证据号核销 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。
