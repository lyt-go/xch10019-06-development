# 野生动物追踪与研究系统

生态学家、野外考察队员和数据分析师共同追踪野生动物活动轨迹，记录行为观测数据，分析种群迁徙规律后按研究周期汇总报告。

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
| 物种登记 | `species_register` | 物种档案 | 物种名称、保护等级、分布区域 |
| 追踪设备 | `tracking_device` | 设备档案 | 设备编号、设备类型、佩戴对象 |
| 位置记录 | `location_record` | 位置数据 | 设备编号、经纬度、海拔高度 |
| 行为观测 | `behavior_observe` | 观测记录 | 观测对象、行为类型、起止时间 |
| 栖息地调查 | `habitat_survey` | 调查数据 | 调查区域、植被类型、水源距离 |
| 种群普查 | `population_census` | 普查记录 | 普查区域、目标物种、调查方法 |
| 迁徙路线 | `migration_track` | 迁徙路径 | 追踪个体、起点区域、途经区域 |
| 救护记录 | `rescue_record` | 救护档案 | 救护对象、发现地点、伤病情況 |
| 遗传样本 | `genetic_sample` | 样本档案 | 样本编号、来源个体、样本类型、温度记录核验 |
| 样本送检 | `sample_submission` | 样本送检单 | 温度范围、阈值时长、累计偏离时长、温度结论、受理资格 |
| 巡护记录 | `patrol_record` | 巡护日志 | 巡护路线、巡护人员、发现情况 |
| 影像档案 | `photo_archive` | 影像记录 | 拍摄对象、拍摄地点、影像类型 |
| 研究成果 | `research_output` | 研究产出 | 成果标题、研究主题、作者团队 |
| 威胁评估 | `threat_assessment` | 评估报告 | 评估对象、威胁类别、威胁程度 |
| 装备管理 | `equipment_mgmt` | 装备档案 | 装备名称、装备类型、购入日期 |
| 公众宣教 | `public_education` | 宣教资料 | 资料名称、宣教主题、目标受众 |
| 合作项目 | `cooperation_project` | 项目档案 | 项目名称、合作机构、项目周期 |
| 数据分析 | `data_analysis` | 分析记录 | 受理类别、数据来源、温度结论、续办资格说明 |
| 年度总结 | `annual_summary` | 总结报告 | 报告年份、覆盖物种、主要发现 |

## 约定

- 全部模块共享`frontend/src/views/WorkbenchView.vue|tsx`和一套资源路由。
- 各模块的校验和状态流转位于对应的服务文件中。
- 列表接口统一返回 `{ items, total, page, size }`，动作接口统一返回 `{ ok, message }`。
- 状态流转只允许在 `app/services` 里改，路由层不做业务判断。

## 样本送检与温度保管核验

样本送检单（`sample_submission`）按样本类型核验运输温度，规则集中在
`app/services/temperature.py`，送检登记与数据分析受理共用同一份判定代码。

- **区间合并**：相交或首尾相接的连续温度区间先合并，再统计累计偏离时长；
  合并区间保留全部来源记录，可追溯每个汇总数字来自哪条原始运输区间。
- **重复去重**：起止时刻完全相同的区间重复提交只算一次，重复项单独列出。
- **临界一致**：累计偏离时长 `>= 阈值` 即「超限」，送检环节和分析受理环节
  调用同一函数，同一条记录不会出现两种结论。
- **旧档案兼容**：遗传样本只填过保存条件文字、没有结构化温度记录时仍可查阅，
  列表与详情标明「旧档案：仅有保存条件文字，无可核验温度记录」。
- **收件补报**：分析员收件后尚未确认期间，采集人可通过
  `POST /api/sample_submission/{id}/supplement-temperature` 补报一次超限温度，
  系统重新合并区间并核验；待收件或已正式受理后不允许补报。
- **预检查与正式分析分开保存**：预检查读数单独存查（`受理类别=预检查`），
  不得充作正式分析结论；正式受理从同一张送检单建立 `受理类别=正式分析` 的记录。
- **签发资格**：未通过样本适用性复核（状态「适用性复核不通过」）的送检单不能
  正式受理，关联的正式分析记录在签发时也会回查送检单并被拦截。

后端领域测试（标准库 unittest，无额外依赖）：

```bash
cd backend
.venv/bin/python -m unittest discover -s tests -v
```
