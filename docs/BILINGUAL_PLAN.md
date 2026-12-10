# PharmRadar 中英双语全栈改造计划（阶段 2 & 阶段 3）

> 业务定位：同一套情报底座同时服务两类原生客户——中文界面面向中国客户（全中文专业情报），英文界面面向海外/英文客户（全英文专业情报）。

---

## 一、当前进度（阶段 1 已完成 ✅）

1. **数据库无损迁移与 FTS5 重建**
   - 迁移脚本：`backend/migrations/versions/2026-12-10_add_bilingual_columns_and_fts5.py`（revision `d4f8a2c91e03`）
   - 本地数据库冷备份：`backend/data/pharm_intelligence.db.bak_pre_i18n`
   - 已通过 `op.add_column` 新增 11 个可空双语列（`Target` 靶点按约定保持不变）：
     - `drug`：`zh_name`、`zh_description`
     - `clinical_trial`：`zh_brief_title`
     - `regulatory_approval`：`zh_indication_summary`
     - `evidence_doc` / `rd_event`：`en_title`、`en_summary`
     - `data_source`：`en_name`、`en_category`、`en_description`
   - 重建 SQLite `drug_fts`、`clinical_trial_fts`、`evidence_doc_fts` 及触发器；存量 103,540 条临床试验等核心表行数 100% 完整。

2. **后端双语解析与 API 底座**
   - 新增 `backend/src/i18n.py`（支持 `?lang=zh|en` 查询参数与 `Accept-Language` 请求头解析，默认 `zh`）。
   - 全量接口 Schema / Router / Service 已支持输出 `display_*` 本地化字段与原始双语字段，并补齐 SQLite `unicode61` 对未分词中文子串的 `LIKE` 检索兜底。
   - `frontend/src/types/api.ts` Zod Schema 已同步更新。

3. **核心药名权威对照表**
   - `backend/data/glossary/inn_zh_map.csv`：已导出核心单药 `1,016` 条，已填权威中文名 `532` 条（其中 `406` 条通过 NMPA 国产/进口本位码目录交叉核验），`484` 条待核验（严格不猜测造词）。
   - 构建与核验脚本：`backend/scripts/build_inn_glossary.py`。

4. **当前验收基线**
   - 后端：`uv run ruff check src tests` 通过；`uv run pytest` **170 passed**。
   - 前端：`pnpm typecheck`、`pnpm lint`、`pnpm test -- --run` **70 passed**。

---

## 二、阶段 2：前端全量 i18n、语言切换与 AI 情报助手双语

### 目标
让前端界面、交互控件、业务数据展示及 AI 情报助手能够根据用户选择的语言（`zh` / `en`）无缝切换，各自呈现原生中文或原生英文体验。

### 实施清单

1. **全局语言状态与切换开关**
   - 在前端持久化当前语言（`localStorage` 键 `pharmradar.locale`，默认 `zh`），并提供全局 `LocaleContext` / Hook。
   - 在 `frontend/src/components/layout/WorkbenchLayout.tsx` 顶部导航栏加入中/英切换按钮（桌面端与移动端抽屉均可切换）。
   - 更新 `frontend/src/api/client.ts`：所有请求自动携带 `Accept-Language` 请求头（或 `?lang=` 参数）；将 `locale` 纳入 TanStack Query 的 `queryKey`，切换语言时自动触发业务数据重拉。

2. **前端 UI 全量国际化（`react-i18next`）**
   - 安装并配置 `i18next` + `react-i18next`，在 `frontend/src/i18n/` 下维护 `zh.json` 与 `en.json` 语言包。
   - 覆盖范围：
     - 侧边栏/顶部导航、页面标题、按钮、表单占位符、分页、空状态、错误提示、登录弹窗与后台管理界面。
     - 后端枚举值字典翻译：`modality`（小分子/单抗/ADC/双抗/CAR-T 等）、`highest_phase` / `phase`、`overall_status`、`event_type`、`severity`、`evidence_tier`、`review_status`、`doc_type`、`source_kind`。
     - 日期与数字本地化格式。

3. **业务页面切换至 `display_*` 本地化字段**
   - 各页面优先渲染后端返回的 `display_*` 字段（如 `display_name`、`display_title`、`display_summary`、`display_description`、`display_indication_summary`）：
     - `DashboardPage`、`RadarPage`、`DrugsPage`、`DrugDetailPage`、`TargetsPage`、`TrialsPage`、`TrialDetailPage`、`EvidencePage`、`AiddFrontierPage`、`AdminPage`。
   - `Target` 靶点维持行业标准符号（`EGFR`、`HER2` 等），不做中文翻译。

4. **AI 情报助手（Chat / Agent）与周报双语**
   - `ChatPanel` / Agent 请求体新增 `locale: "zh" | "en"` 字段。
   - 后端 `backend/src/chat/service.py`、`backend/src/agent/service.py`、`backend/src/agent/tools.py` 根据 `locale` 调整系统提示词与工具检索返回字段，约束 AI 助手使用当前界面语言作答并引用对应语言标题/摘要。
   - `backend/src/intelligence/reporter.py` 周报生成器支持按 `locale` 输出中/英文周报。

### 阶段 2 验收标准
- 前端：`pnpm typecheck && pnpm lint && pnpm build && pnpm test -- --run` 全部通过。
- 后端：`uv run ruff check src tests && uv run pytest` 全部通过。
- 浏览器 E2E（`chrome-devtools-mcp`）：桌面端（`1440x900`）与移动端（`390x844`）分别验证中/英文切换、所有核心页面渲染、AI 对话输出语言及零 Console/4xx/5xx 报错。

---

## 三、阶段 3：第一批离线高价值回填 + 第二批 MiniMax 线上翻译引擎

### 翻译来源保护机制（硬规则）
通过各表 `extra_meta.i18n_source`（或独立状态字段）记录译文来源：
- `OFFICIAL_INN`：NMPA/WHO 权威词表精确匹配
- `CURATED_INN`：第一批离线精译与核校
- `ADMIN`：管理员在复核台人工锁定
- `MINIMAX`：线上 MiniMax 自动翻译

**保护规则**：线上 MiniMax 引擎与自动采集管线**绝不能覆盖** `OFFICIAL_INN`、`CURATED_INN` 和 `ADMIN` 标记的字段。

---

### 第一批：离线高价值回填（建立全站黄金底座）

1. **Step 3.1：SQL 零成本同语种预填**
   - 将英文源的 `rd_event.title`（约 7,074 条）和 `evidence_doc.title`（约 15,000 条）直接拷贝写入各自的 `en_title` 列。

2. **Step 3.2：导入权威词表至 `drug.zh_name`**
   - 编写幂等导入脚本，将 `backend/data/glossary/inn_zh_map.csv` 中已核定词条写回 `drug.zh_name`（标记 `OFFICIAL_INN` / `CURATED_INN`），并按盐基规则扩展匹配盐类药物；研发代号（如 `AZD*`、`SHR-*`、`DS-*`）保留英文原名。
   - 重建 `drug_fts` 索引。

3. **Step 3.3：高价值业务文本离线精译（分批导出 → 翻译 → 校验 → 写回）**
   - `data_source`（43 条）：补齐 `en_name`、`en_category`、`en_description`。
   - 头部活跃 `organization`（按关联试验/事件数前 500 家）：补齐 `zh_name`。
   - `regulatory_approval`（1,666 条有 `indication_summary` 的记录，先按文本去重）：补齐 `zh_indication_summary`。
   - 高优/近期 `rd_event`（约 1,000～2,000 条 P0/P1 及近期事件）：补齐 `en_title`、`en_summary`。

---

### 第二批：MiniMax 线上翻译引擎（长尾与增量）

1. **独立配置与客户端封装**
   - 在 `backend/config/.env.example` 与配置类中新增独立翻译配置，避免与对话模型配额耦合：
     - `TRANSLATION_ENABLED`
     - `TRANSLATION_BASE_URL`
     - `TRANSLATION_API_KEY`
     - `TRANSLATION_MODEL`
     - `TRANSLATION_CONCURRENCY`
     - `TRANSLATION_TIMEOUT_SECONDS`
   - 新增 `backend/src/intelligence/translator.py` 异步翻译服务（基于 `httpx` / OpenAI 兼容接口）。

2. **防幻觉三道防线**
   - **动态术语注入**：翻译每条试验/事件/文献前，自动提取关联的 `drug`（含 `inn_zh_map.csv`）、`organization`、`target` 对照表拼入 Prompt。
   - **硬约束指令**：明确要求“未在术语表中的英文药名、研发代号、靶点符号必须保留英文原文，严禁自行音译造词”。
   - **结构化校验**：强制 JSON 输出并校验目标语种字符比例与非空性，失败记录错误不写脏数据。

3. **双调度模式**
   - **增量采集自动翻**：新入库的 `rd_event`、`evidence_doc`、`regulatory_approval`、`clinical_trial` 自动触发异步翻译补齐另一语种（中文源公告自动中译英，英文源自动英译中）。
   - **10.3 万条长尾存量策略**：
     - **在线懒翻译 + 写回缓存**：前端请求目标语言时若译文为空，接口**立即返回原文兜底（不阻塞渲染）**，同时把该页缺失记录丢入后台异步翻译队列，由 MiniMax 翻译写回数据库，后续访问直接命中。
     - **后台低速补齐 CLI**：提供可限速、可断点续传的 CLI 命令（按 P0/P1 事件 → 近期文献 → III 期临床 → 早期临床优先级），可在低峰期逐步跑完存量。

4. **管理员人工兜底（`/admin`）**
   - 在已有的管理员复核台中增加药名/事件译文快捷编辑能力，人工保存后自动锁定为 `ADMIN`。

### 阶段 3 验收标准
- 单元测试覆盖：Mock MiniMax 响应测试、防覆盖保护规则测试（`MINIMAX` 不得覆写 `OFFICIAL_INN`/`CURATED_INN`/`ADMIN`）、盐基组合与回填幂等性测试。
- 回填后验证中英文 FTS5 检索及 `display_*` 接口在两种语言下均无空白、无乱码。

---

## 四、下次开工前待确认项
1. MiniMax 翻译配置是否确认使用独立的 `TRANSLATION_*` 环境变量（与对话模型分开）。
2. 抽检 [inn_zh_map.csv](file:///c:/Users/wujun/Documents/projects/pharm_intelligence/backend/data/glossary/inn_zh_map.csv) 中已填的 `532` 条药名译文是否符合预期。
