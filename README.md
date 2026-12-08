# PharmRadar · 药研雷达（全球新药研发情报平台）

> 对标 [智慧芽新药情报库 (PatSnap Synapse)](https://synapse.zhihuiya.com/) 的新药管线追踪、靶点竞争格局与多源情报决策系统。**MVP 阶段聚焦“全球抗癌药（肿瘤领域）”垂直赛道**，跑通全链路闭环后再横向扩展至自免、代谢、CNS 等疾病领域。

---

## 1. 项目定位与 MVP 边界

生物医药研发与投研信息高度碎片化——药物分子与靶点机制散落在生信/化学公共库，临床进展登记在各国试验注册平台，获批与审评动态发布于药监机构，而最新的管线披露、BD 交易与早期信号则往往第一时间出现在企业财报、肿瘤学术会议摘要及垂直行业媒体中。

**PharmRadar（药研雷达）** 采用 **“垂直病种切入 → 全维图谱穿透”** 策略：**MVP 阶段严格限定于抗癌药（实体瘤 + 血液瘤）**。肿瘤领域具备全球研发管线最密集、疾病分类标准清晰（OncoTree / MeSH Neoplasms）、临床终点高度结构化（`OS` / `PFS` / `ORR` / `DoR` / `HR` / `TRAE`）以及药物模态丰富（小分子靶向、单抗、双抗、ADC、PROTAC、CAR-T/TCR-T、肿瘤疫苗如 mRNA-4157/V940）的特点，最适合验证知识图谱与 AI 抽取能力。

系统核心解决三大问题：

1. **一次检索，多维穿透**：打通 **抗癌药物（Drug）— 肿瘤靶点/标志物（Target/Biomarker）— 癌种适应症（Indication）— 临床试验（Trial）— 研发机构（Organization）— 文献/会议/监管证据（Evidence）** 六大核心实体。
2. **动态追踪，变更留痕**：保留临床试验招募状态、入组人数、预计完成时间、主要终点及审批节点的关键字段变更历史（Changelog），精准捕捉管线推进、延期、安全性搁置（Clinical Hold）或失败终止信号。
3. **证据分级，辅助决策**：区分监管文件、临床注册、顶刊/肿瘤年会摘要、预印本、企业披露与媒体快讯的证据等级，支持单药档案导出、靶点竞争格局透视及抗癌药研发日/周/月报自动生成。

---

## 2. 系统总体架构

系统采用分层解耦架构，将底层多源采集、AI 清洗对齐、核心图谱存储与上层情报应用分离：

```mermaid
flowchart TB
    subgraph L1["1. 多源数据接入层 (L1–L4 分级采集)"]
        S1["L1 官方免费 REST / GraphQL API<br/>ClinicalTrials.gov v2 · openFDA · PubMed<br/>ChEMBL · UniProt · PubChem · Open Targets · SEC EDGAR"]
        S2["L2 官方定期 Bulk 数据包<br/>FDA Orange/Purple Book · EMA JSON<br/>TTD 靶点库 · WHO ICTRP (含中国 ChiCTR)"]
        S3["L3 公开网页与 RSS<br/>药企 Newsroom · FierceBiotech · 港交所 18A<br/>巨潮资讯 CNINFO (A股药企) · AIDD 预印本/期刊 RSS"]
        S4["L4 强反爬/封闭生态合规替代<br/>精选 12 个公众号 / 会议摘要 / CDE 快照<br/>通过 HITL 导入与标准 RSS 接入"]
    end

    subgraph L2["2. 异步采集、实体消歧与 AI 抽取层 (CLI & Pipeline)"]
        P1["Typer 异步采集 CLI (httpx.AsyncClient)<br/>Semaphore 限流 · 指数退避 · 快照 Diff"]
        P2["三层实体消歧 (entity_alias)<br/>权威 ID 精确匹配 → 归一化别名 → 人工复核队列"]
        P3["LLM 增量事件与终点抽取<br/>获批/临床推进/OS·PFS·ORR/失败终止"]
    end

    subgraph L3["3. 存储与检索加速演进层 (Storage & Search)"]
        D1[("MVP 阶段主库与全文检索<br/>SQLite WAL (aiosqlite) + FTS5 虚拟表<br/>Hub-and-Spoke 关联 + 多态边表")]
        D2[("成长/千万级演进架构<br/>PostgreSQL 16 (分区/JSONB) + Meilisearch<br/>pgvector (RAG) + MMseqs2 (序列) + Redis")]
    end

    subgraph L4["4. 业务领域服务与展示层 (FastAPI + React 19)"]
        M1["全球抗癌药概览"]
        M2["重大突破与失败雷达"]
        M3["抗癌药物资料库"]
        M4["靶点/癌种竞争格局"]
        M5["临床试验与 Diff 追踪"]
        M6["医学证据与终点分析"]
        M7["后台管理与周报导出"]
        M8["AIDD 前沿工作台"]
    end

    S1 & S2 & S3 --> P1
    S4 -->|"HITL 投喂 / 标准 RSS"| P2
    P1 --> P2 --> P3 --> D1
    D1 -.->|"SQLAlchemy 2.0 平滑演进"| D2
    D1 & D2 --> M1 & M2 & M3 & M4 & M5 & M6 & M7 & M8
```

---

## 3. 数据信息源裁剪与全景规划（抗癌药 MVP 导向）

[数据信息源汇总.xlsx](./数据信息源汇总.xlsx) 共整理了 **50 个泛生命科学公共数据库** 与 **50 个泛生物医药公众号**。由于 MVP 聚焦**全球抗癌药研发情报**，若全量接入不仅研发成本高，还会引入大量生信代码教程、泛健康科普、非肿瘤专病与原始测序噪音。因此，项目遵循 **“高信噪比白名单裁剪 + 肿瘤垂直源精准增补”** 原则重构数据源体系：

### 3.1 公共数据库裁剪矩阵（50 选 13，剔除原始组学仓库与非肿瘤队列）

| 接入梯队 | 业务角色 | 精选纳入数据源（源自 `公共数据库1`） | 明确暂缓/剔除项（约 37 个）与合规说明 |
| :--- | :--- | :--- | :--- |
| **P0 核心底座**<br>*(MVP 必接 · 6个)* | 构建“抗癌药-靶点-肿瘤临床试验-文献”主干实体与标准 ID | • **临床注册**：`ClinicalTrials.gov`（限定肿瘤/Neoplasms 检索域）<br>• **药物与靶点**：`ChEMBL`、`TTD`、`UniProt`<br>• **小分子参照**：`PubChem`<br>• **医学文献**：`PubMed / PMC`（含预印本标识） | `DrugBank` 虽权威但商业授权严格，MVP 以完全开放的 **ChEMBL + PubChem + TTD** 组合作为主档底座 |
| **P1 肿瘤机制层**<br>*(V1 深化 · 7个)* | 支撑肿瘤驱动突变、伴随诊断标志物、免疫表位与靶点结构透视 | • **肿瘤基因组与细胞系**：`TCGA`、`CCLE (DepMap)`、`COSMIC`<br>• **临床致病变异**：`ClinVar`<br>• **免疫新抗原表位**：`IEDB`（服务肿瘤疫苗/TCR-T）<br>• **通路与 3D 结构**：`Reactome`、`AlphaFold DB / PDB` | **明确剔除/暂缓**：重症队列（`MIMIC-IV`、`eICU`）、国民营养（`NHANES`）、宏基因组（`IMG/M`）及面向湿实验/生信复现的原始测序存储库（`GenBank`、`ENA`、`DDBJ`、`GEO`、`PRIDE` 等），避免偏离新药情报主航道 |

### 3.2 公众号信源精选白名单（50 选 12 核心池，剔除 30+ 泛科普与生信教程号）

原表 50 个公众号横跨科研教学、医院管理、大众科普与医药销售。针对**抗癌药管线、临床读出、监管获批与 BD 交易**，裁剪为三级漏斗：

| 梯队 | 精选账号（源自 `公众号1`） | 入选理由与提取重点 |
| :--- | :--- | :--- |
| **T1 核心必接池**<br>*(12 个 · 高信噪比)* | • **新药数据与 BD**：`医厦(PharmaCube)`（医药魔方）、`摩熵医药`、`PharmaDJ (药渡)`、`研发客`、`氨基观察`<br>• **全球快讯**：`即刻药闻`、`药明康德` *(同属药明系，采集做标题/正文去重)*<br>• **肿瘤与疗法垂直**：`菠萝因子`（专攻抗癌药与肿瘤机制）、`细胞 therapy`（CAR-T/NK 细胞治疗）<br>• **顶刊临床与机制**：`The Lancet 新英格兰医学杂志`（NEJM医学前沿）、`柳叶刀TheLancet`、`BioArt` | 直接高频产出抗癌药 I–III 期临床结果读出、FDA/NMPA 获批、突破性疗法认定、ADC/双抗/细胞治疗管线进展及 License-in/out 交易事件 |
| **T2 关键词过滤池**<br>*(6 个 · 按需补充)* | `奇点网`、`学术经纬`、`Nature Portfolio`、`Cell Press细胞科学`、`智药局`（AI抗癌药研发）、`医脉通`（肿瘤临床指南更新） | 综合医学或前沿技术号，仅当标题/摘要命中**肿瘤词典、靶点名或抗癌药代号**时才进入 LLM 抽取管道 |
| **明确剔除池**<br>*(32 个 · 不接入 MVP)* | • **非肿瘤专病**：`Brainnews`（脑科学/神经精神）<br>• **生信教程/SCI写作**：`生信技能树`、`生信菜鸟团`、`单细胞天地`、`TCGA数据挖掘`、`基因组学与生物信息学`、`基因宝典`、`生物学霸`、`梅斯医学`<br>• **泛科普/医管/GMP/销售**：`科普中国`、`果壳`、`健康界`、`华医网`、`医药代表`、`蒲公英Ouryao`、`赛柏蓝`、`丁香园`（大众号）、`生辉`、`DeepTech深科技`、`测序中国`、`科研圈`、`iNature` 等 | 以代码教学、医院行政管理、厂房 GMP、外企人事或泛大众科普为主，几乎不产生结构化抗癌药管线事件，剔除后可降低 **70%+ 抓取噪音与 Token 消耗** |

> **建议表外增补的 3 个纯肿瘤垂直中文号**：`肿瘤资讯`（良医汇）、`丁香园肿瘤时间`、`医脉通肿瘤科`——这三个账号虽不在原表 50 个泛生物医药名单内，但对 ASCO / ESMO / CSCO 抗癌新药临床数据读出的中文跟进速度与准确度居行业首位。

### 3.3 对标 Synapse 必补的肿瘤监管、披露与会议信源

为补齐从“基础信息”到“专业抗癌药情报系统”的闭环，MVP 与后续版本重点纳入以下官方信源：

1. **肿瘤监管与审评审批库（MVP 必接 `openFDA` + `EMA`）**：美国 **openFDA / Drugs@FDA**（FDA Oncology Center of Excellence 抗癌药获批、适应症扩展与说明书更新）与欧盟 **EMA Medicines Data**（官方每日人用药品授权、孤儿药认定与 EPAR 结构化数据）；后续扩展中国 **NMPA / CDE**（抗癌药 IND/NDA 受理、突破性治疗品种公示）。
2. **头部药企与核心肿瘤 Biotech 一手披露（分层接入，不写单站重型爬虫）**：
   - **P0 — `SEC EDGAR` 配置化扩充（L1 官方 API）**：覆盖礼来（Eli Lilly）、默沙东、阿斯利康、BMS、辉瑞、强生、诺华、艾伯维、安进、吉利德、Moderna 及核心肿瘤 Biotech 的 `8-K / 6-K / 10-Q / 10-K / 20-F` 披露（标注为 `L3_企业披露`）。
   - **P1 — 药企官方 IR / Newswire RSS 聚合（L3 公开订阅）**：针对千亿美元级大药企单个早期/中期肿瘤管线常不触发 SEC `8-K` 重大性门槛的盲区，以及非美股头部药企（**罗氏 Roche、第一三共 Daiichi Sankyo**）与港股/A股重点肿瘤药企（**恒瑞医药、信达生物、康方生物、科伦博泰**），统一接入药企官方 IR Newsroom RSS 及 Newswire 订阅流，经肿瘤词典与药物别名过滤后入库，第一时间捕获临床读出、PDUFA/受理与 BD 交易。
   - **P2 — 港交所披露易、巨潮资讯（A 股）与季报管线快照**：补充港股 18A 肿瘤药企（信达、康方、科伦博泰等）自愿性公告，接入**巨潮资讯（CNINFO）**覆盖 12 家 A 股头部创新药企（恒瑞医药、百济神州、荣昌生物、君实生物、迪哲医药、百利天恒等）的研发/获批/BD 临时公告（自动过滤治理与财务噪音），并在财报季对头部药企 Pipeline 表做低频季度对账，识别“悄悄砍管线”。
3. **全球五大肿瘤学会议摘要（抗癌药情报核心护城河）**：**ASCO**（美国临床肿瘤学会）、**ESMO**（欧洲肿瘤内科学会）、**AACR**（早期靶点与临床前抗癌药）、**ASH**（血液瘤核心会议）、**SITC**（肿瘤免疫治疗学会）公开题录与开放摘要。
4. **多国临床注册与医药专利（V2 扩展）**：中国 **CTR / ChiCTR**、欧盟 **EU CTIS**，以及 FDA Orange/Purple Book 与 USPTO PatentsView / Lens.org 化合物及序列核心专利。

### 3.4 信源接入策略与合规采集边界（L1–L4 能力矩阵）

政府与行业网站并非均有官方 API。为保障系统 **7×24 稳定运行且严守合规红线（不编写验证码破解、登录绕过或 WAF 对抗脚本）**，所有信源按获取方式分为四级处理：

| 采集级别 | 获取机制 | 覆盖信源 | 自动化与替代策略 |
| :--- | :--- | :--- | :--- |
| **L1：官方免费 REST / GraphQL API** | 标准 JSON/XML/GraphQL 接口，遵守速率限制与规范请求头 | • **ClinicalTrials.gov API v2** *(本机实测直连 HTTP 200)*<br>• **openFDA API**（含审批 & Orange Book）*(本机实测 200)*<br>• **PubMed / Europe PMC API** *(本机实测 200)*<br>• **ChEMBL / UniProt / Open Targets GraphQL v4** *(本机实测 200)*、PubChem<br>• **SEC EDGAR API**（需规范邮箱 User-Agent；配置化追踪头部药企与核心肿瘤 Biotech 的 `8-K/6-K/10-Q/10-K/20-F`）<br>• **USPTO PatentsView / Lens.org Patent API** | **100% 稳定自动化**：共享 `httpx.AsyncClient` + `Semaphore` 并发限流 + 指数退避重试 + 断点游标 |
| **L2：官方定期 Bulk 数据包** | 官网提供 `.zip` / `.csv` / `.xlsx` / `.txt` / `.json` 全量或定期快照 | • **FDA Orange Book & Purple Book**（专利与独占期到期日）<br>• **欧盟 EMA**（官方每日更新 JSON/Excel 药品全表）<br>• **TTD 靶点库**（离线文本包支持靶点研发阶段导入）<br>• **WHO ICTRP**（聚合全球含**中国 ChiCTR** 的标准 XML/CSV 快照） | **100% 稳定自动化**：定时下载官方包并在本地算 Diff，稳定性远高于脆弱网页爬虫 |
| **L3：公开网页 / RSS 源** | 无 API，但公开访问且无验证码拦截 | • 药企官方 IR Newsroom RSS / Newswire（PR Newswire · Business Wire · GlobeNewswire）与官网新闻爬虫（6 家国内药企）<br>• **AIDD 学术文献（17 路纯 RSS/RDF）**：arXiv (`q-bio.BM`/`QM` · `cs.LG` · `physics.chem-ph`)、bioRxiv/medRxiv（RDF 1.0）、*Nature* 子刊与 *J. Cheminformatics*<br>• 英文医药快讯 RSS（FierceBiotech / BioSpace）<br>• **港交所披露易（18A 药企）**与**巨潮资讯 CNINFO（A 股 12 家头部药企）** | **温和合规采集**：优先标准 RSS/RDF/公开 JSON（arXiv 等严禁刷 REST API 防封 IP），单域限速并遵守 `robots.txt` |
| **L4：强反爬 / 封闭生态** | 图形/滑块验证码、动态签名加密或封闭权限 | • **中国 NMPA / CDE**（临床试验登记与审评公示）<br>• **微信公众号**（T1 精选 12 个号）<br>• **ASCO / ESMO 付费全文** | **不做反爬对抗**，采用以下三条务实合规替代路径 |

#### 针对 L4（中国 CDE、微信公众号）的三条合规替代路径
1. **国际官方源曲线覆盖中国创新药**：中国头部肿瘤 Biotech（百济、信达、康方、科伦博泰、恒瑞等）核心管线多为中美双报或国际多中心，通过 `ClinicalTrials.gov` 的 `LocationCountry=China` 即可直接拉取大量中国抗癌试验；国内 IIT 试验可通过 `WHO ICTRP` 同步 `ChiCTR`；18A 药企动态通过港交所披露易与 `SEC EDGAR` 捕获。
2. **HITL 人工投喂与标准 RSS 接入（`/admin/import`）**：在后台提供“单篇链接 / 正文粘贴 / 官方表格拖拽导入器”，人工阅读或导出高价值内容后丢入管道，由 LLM 自动提取药物、靶点与 `OS/PFS/ORR` 并挂载至知识图谱；公众号如需自动汇总，仅在外部自托管合规 RSS 流后由系统拉取标准 RSS/Atom XML。
3. **商业合规 API 采购（未来产品化阶段）**：如需国内 CDE 全量审评队列与 CNIPA 专利法律状态，优先对接已清洗授权的第三方医药数据 API。

---

## 4. 核心领域模型、多实体关联与大规模检索演进

### 4.1 实体关联结构：Hub-and-Spoke（规范主档中心）+ 统一多态证据边表

针对“药物、靶点、生物序列、癌种适应症、临床试验、文献、专利、新闻”多维实体交织与后续零改表扩展需求，平台采用 **强结构规范主档（Hubs） + 统一别名路由（Alias） + 通用多态证据边表（PolyEdge）** 架构：

```mermaid
flowchart TB
    subgraph Hubs["核心规范实体主档 (单数蛇形命名 · Strong Schema Hubs)"]
        D["drug 药物主档<br/>锚点: ChEMBL / UNII / PubChem"]
        T["target 靶点主档<br/>锚点: HGNC / UniProt / Ensembl"]
        S["bio_sequence 生物序列<br/>FASTA · CDR · SHA-256 哈希"]
        I["indication 癌种树<br/>OncoTree/MeSH · parent_id + path"]
        O["organization 机构主档<br/>ROR / CIK / 标准名"]
    end

    subgraph Norm["统一实体消歧枢纽"]
        A["entity_alias 统一别名表<br/>normalized_key 索引<br/>DS-8201 / T-DXd / 德曲妥珠单抗 → drug_id"]
    end

    subgraph StrongEdges["高频主路径显式关联表 (B-Tree 联合索引)"]
        E1["drug_target (MoA) · trial_drug<br/>trial_indication · drug_org"]
    end

    subgraph Docs["多源内容、变更与事件 (含 extra_meta JSON 扩展槽)"]
        C1["clinical_trial + trial_changelog + clinical_result"]
        C2["regulatory_approval (openFDA / EMA)"]
        C3["patent (Phase 3 IP 扩展)"]
        C4["evidence_doc (PubMed / SEC / 会议 / 快讯)"]
        C5["rd_event (突破/失败预警雷达)"]
    end

    subgraph PolyEdge["通用多态关联边表 (零改表扩展新信源)"]
        L["doc_entity_link<br/>(doc_type, doc_id) ↔ (entity_type, entity_id)<br/>relation_role · confidence · review_status"]
    end

    A --> Hubs
    Hubs <--> StrongEdges <--> C1 & C2
    Docs <--> L <--> Hubs
    D --- S
    T --- S
    C1 & C2 & C4 --> C5
```

#### 关键数据治理机制
- **三层同义词消歧漏斗（`entity_alias`）**：① **权威外部 ID 精确匹配**（`ChEMBL ID` / `UNII` / `PubChem CID` / `UniProt`）→ ② **`normalized_key` 词典映射**（剥离空格、连字符并转小写，如 `BMS-986016` → `bms986016`）→ ③ **低置信度兜底**（拆解联合用药字符串并过滤 `Placebo`/`Saline` 等背景词后，未命中项标记 `review_status = PENDING` 进入 `/admin` 人工复核队列，绝不强行误合并）。
- **零改表扩展新信息源（`doc_entity_link`）**：药物—靶点—试验等核心筛选主路径保持强类型关联表与联合索引以保证统计极速；而论文、专利、SEC 财报、会议摘要、公众号新闻等异构文档均带 `extra_meta` JSON 扩展字段，并通过 `(doc_type, doc_id) ↔ (entity_type, entity_id)` 多态边表挂载到药物/靶点/癌种，后期接入新信源无需频繁改动主表结构。
- **癌种层级物化路径检索（`indication.path`）**：采用物化路径（如 `/neoplasm/thoracic/nsclc/luad`）存储肿瘤谱系，查询“肺癌”时通过 `LIKE '/neoplasm/thoracic/%'` 前缀索引单次穿透全部亚型，免去递归查询开销。
- **生物序列存储分工（`bio_sequence`）**：关系主库存储序列原文、类型（抗体/ADC/mRNA/靶点蛋白）及 `sequence_hash`（SHA-256），支撑毫秒级精确查重；Phase 3 需要做 CDR 模糊/相似度比对时，异步同步至专业生信检索工具 **MMseqs2 / BLAST+** 计算后回查 `drug_id`。
- **字段级变更审计（`trial_changelog`）**：每次增量同步自动比对关键字段快照，精准留痕招募状态变更（如 `Recruiting -> Terminated`）、阶段跃升、入组人数与预计完成时间调整。

### 4.2 存储选型与大规模检索加速演进

依托 **SQLAlchemy 2.0 异步 ORM** 解耦底层方言，系统按数据规模平滑演进，避免早期过度运维，同时杜绝后期性能瓶颈：

| 演进阶段与数据规模 | 主数据库 | 检索与计算加速方案 | 预期响应 |
| :--- | :--- | :--- | :--- |
| **MVP 阶段**<br>*(抗癌药全量：~10万试验 / ~2万药 / ~30万文献摘要)* | **SQLite**（`aiosqlite` + **WAL 模式** + 复合 B-Tree 索引） | • **SQLite FTS5** 虚拟表（覆写 `drug + entity_alias`、`clinical_trial` 标题、`evidence_doc` 摘要全文倒排索引）<br>• `indication.path` 前缀索引 + SQL-first 聚合 | **10 ~ 50 ms**（单机零额外中间件，1GB 内流畅运行） |
| **成长与千万级阶段**<br>*(全病种 + 千万级文献 / 全球专利 / 全量新闻)* | **PostgreSQL 16+**（`asyncpg` + 按年份时间分区 + `JSONB` GIN 索引 + `pg_trgm` 模糊索引） | • **Meilisearch** *(或 OpenSearch)*：承接对标 Synapse 的左侧多维分面计数（Faceted Search）与毫秒级中英文全文高亮检索<br>• **`pgvector` (HNSW)**：向量语义检索与 RAG 问答<br>• **MMseqs2**：抗癌大分子/抗体序列相似度检索<br>• **物化视图 / Redis**：缓存首页大盘统计，拒绝高频全表 `GROUP BY` | **20 ~ 100 ms**（千万级稳定可支撑） |

---

## 5. 核心功能模块规划

融合智慧芽 Synapse 的商业分析范式与研发一线的高频追踪需求，系统规划 **7 大功能模块**：

1. **全球态势概览（Global Dashboard）**
   - 核心资产大盘统计（药物、靶点、临床试验、研发事件、临床结果、文献/资讯总量）。
   - 按研发阶段（Preclinical / Phase I–III / NDA / Approved）、药物模态（小分子、单抗、双抗、ADC、PROTAC、mRNA、CAR-T 等）及疾病领域分布的可视化透视。
2. **重大突破与风险雷达（Breakthrough & Risk Radar）**
   - 实时汇聚获批上市、突破性疗法认定、期中数据读出、重磅 BD 交易，以及**临床失败、安全性搁置（Clinical Hold）、管线砍除**等负面预警事件。
   - 支持按时间窗口、重要度评级、事件类型、证据等级多维过滤，一键展开中文结构化摘要与原始出处。
3. **全球新药与管线资料库（Drug & Pipeline Database）**
   - 支持研发代号、中英文药名、靶点组合、作用机制（MoA）、技术路线、最高研发阶段精准检索。
   - 单药全景详情页：化学结构/生物序列外链、靶点通路图谱、全球研发阶段矩阵、关联试验时间轴、监管获批历史，支持一键导出单药调研档案（Markdown / PDF / Excel）。
4. **靶点成药性与竞争格局工作台（Target Landscape, `/targets`）**
   - 靶点全景画像：整合 UniProt、**Open Targets Platform**（肿瘤疾病关联评分、`SM/AB/PR/OC` 四模态可成药性、安全警示事件）与 **TTD**（治疗靶点开发阶段与历史获批/临床药物上下文），联动本地关联抗癌药管线（`/api/v1/targets`）。
   - 支持按可成药性模态、已富集状态过滤并一键跳转对应药物详情与管线矩阵，辅助立项查新与差异化赛道筛选。
5. **临床试验动态追踪（Clinical Trial Tracker）**
   - 按登记号（NCT/CTR）、申办方、适应症、生物标志物、入组状态与结果公布情况检索。
   - 时间线视图直观对比每次注册信息更新的前后字段差异（Diff View）。
6. **医学证据与临床终点库（Medical Evidence & Endpoints）**
   - 结构化提取并对齐肿瘤及重大疾病核心终点（如 `OS`、`PFS`、`ORR`、`DoR`、`HR`、`p-value`、3级以上治疗相关不良事件 `TRAE`）。
   - 关联试验分组方案、入组人群特征（几线治疗、生物标志物表达水平）、顶刊论文与会议摘要。
7. **机构尽调、监控预警与自动化报告（Org Profile, Alerts & Reports）**
   - 药企/科研机构管线全景、核心技术平台与合作交易网络。
   - 针对特定靶点、药物或竞品公司配置订阅监控，自动汇总生成**中文情报日报 / 周报 / 月报**，支持列表 CSV/Excel 导出与后台采集质量巡检。
8. **AIDD 前沿情报工作台（AIDD Frontier, `/aidd`）**
   - 每日聚合 arXiv / bioRxiv / medRxiv 与权威期刊 RSS/RDF 的 AI 药物发现文献简报（`/api/v1/intelligence/aidd-papers`），覆盖 10 大 AIDD 子方向分面计数、0–100 相关性评分、同行评审/预印本筛选及肿瘤相关过滤。
   - 集成 AI 制药产业 BD/合作动态流，以及 `Open Targets`、`TTD`、`awesome-AIDD`、`TDC`、`AIDD Idea Atlas`、`EU AIDD Project` 等开源基准与知识库直达导航。

---

## 6. 技术栈与工程规范

项目严格遵循现代 Python（`>=3.11`，本机实测 `3.13.3`）与 **FastAPI 领域驱动异步架构**规范：

| 层级 | 技术选型 | 核心工程规范 |
| :--- | :--- | :--- |
| **Web 与并发** | `FastAPI >= 0.115` · `Uvicorn` · `PyJWT >= 2.9` | • 使用 `@asynccontextmanager` `lifespan` 管理 Typed State 与共享 `httpx.AsyncClient`（禁用 `@app.on_event`）<br>• 依赖注入一律采用 `Annotated[T, Depends(...)]` 与校验依赖链<br>• 仅在 `local/staging` 环境开启 `/docs` 与 `/redoc`，鉴权使用 `PyJWT`（禁用 `python-jose`）<br>• 异步路由严禁阻塞调用；同步 Excel 导出等操作统一用 `run_in_threadpool` 包装 |
| **ORM 与异步迁移** | `SQLAlchemy >= 2.0` (`AsyncSession`) · `Alembic >= 1.13` | • 全异步 `async_sessionmaker` + 2.0 `select()` / `Mapped[]` / `mapped_column()` 风格<br>• **单数蛇形表名**（如 `drug`、`clinical_trial`）、显式 `MetaData` 约束命名规范、时间字段统一 `_at` / `_date` 后缀<br>• 采用 `alembic init -t async migrations` 与日期前缀迁移文件名 |
| **存储与搜索** | MVP：`aiosqlite` (WAL + FTS5)<br>扩展：`PostgreSQL 16 (asyncpg)` + `Meilisearch` + `pgvector` + `MMseqs2` | • 聚合、连接与分面筛选遵循 **SQL-first，Pydantic-second**<br>• 借助 `SQLAlchemy` 方言解耦，MVP 零成本本地跑通，数据量增长后平滑迁移 PG 与专用搜索引擎 |
| **Schema 与配置** | `Pydantic >= 2.7` · `pydantic-settings >= 2.4` | • 全面使用 Pydantic V2（`StrEnum`、`ConfigDict`、`@field_serializer` 统一 UTC 序列化，禁用 V1 `.dict()` 与 `json_encoders`）<br>• 每个业务域独立维护 `BaseSettings` 配置类 |
| **异步采集与任务** | `httpx >= 0.27` · `asyncio.TaskGroup` · `Typer` *(Phase 2 接 `Arq / Celery`)* | • **禁用 `BackgroundTasks` 运行长耗时采集任务**（无重试、进程退出即丢失）<br>• MVP 通过独立 Typer 异步 CLI 调度与断点数采；跨协程复用共享 `AsyncClient` 并用 `Semaphore` 限流 |
| **前端工作台** | `React 19` + `TypeScript` + `Vite` + `Tailwind CSS` + `TanStack Query` *(保留 `Jinja2` 过渡路由)* | • 前后端分离，开发期通过 Vite Proxy 转发 `/api` 与 `/health`；Zod 强校验接口契约，提供全工作台检索与可成药性/AIDD 前沿双栏看板 |
| **AI 抽取管道** | LLM Structured Output · 生物医学词典匹配 | • 仅对高价值增量事件触发抽取，输出强制绑定证据等级（`L1–L4`）与原始出处链接 |
| **工具链与测试** | `uv` · `ruff >= 0.6` · `pytest` · `pytest-asyncio` | • `pyproject.toml` + `uv.lock` 管理依赖；`ruff check --fix` + `ruff format` 替代 Black/isort/flake8<br>• 使用 `httpx.AsyncClient(ASGITransport(app=app))` + 真实临时异步 SQLite + `app.dependency_overrides` 测试 |

---

## 7. 项目目录结构（按业务领域分包）

遵循 **Bounded Context（领域边界）** 组织代码，避免传统按文件类型（`models/`、`views/`）切分导致的跨层耦合；跨领域导入一律使用模块别名（如 `from src.drugs import service as drug_service`），禁止 `import *`：

```text
pharm_intelligence/
├── pyproject.toml                   # PEP 621 元数据、uv 依赖与 ruff/pytest 配置
├── uv.lock                          # 锁定依赖版本
├── alembic.ini                      # 异步迁移配置 (日期前缀命名模板)
├── migrations/                      # alembic init -t async migrations 脚本目录
├── data/                            # SQLite WAL 库文件、种子词典与导出文件 (.gitignore)
├── templates/                       # Jinja2 中文看板模板 (HTMX + ECharts)
├── static/                          # 静态资源 (CSS / JS / 图标)
├── src/
│   ├── main.py                      # FastAPI 应用入口 + lifespan (typed state) + 路由挂载
│   ├── config.py                    # 全局 BaseSettings (DATABASE_URL / ENVIRONMENT)
│   ├── database.py                  # AsyncEngine + async_sessionmaker + MetaData 约束命名 + get_db
│   ├── models.py                    # 共享 ORM Base 与 Pydantic CustomModel (UTC field_serializer)
│   ├── exceptions.py                # 全局异常基类与统一 HTTP 错误响应
│   ├── cli.py                       # Typer 异步 CLI (seed-sources / sync / report)
│   ├── drugs/                       # 【药物与靶点域】drug / entity_alias / target / bio_sequence / indication
│   │   ├── router.py                # /api/v1/drugs & /api/v1/targets 接口
│   │   ├── schemas.py               # Pydantic V2 请求/响应模型
│   │   ├── models.py                # ORM 模型 (含 indication.path 物化路径)
│   │   ├── service.py               # 三层实体消歧与靶点聚合查询
│   │   ├── dependencies.py          # Annotated 校验依赖 (valid_drug_id 等)
│   │   ├── constants.py             # 模态枚举、排除背景词常量
│   │   └── exceptions.py            # DrugNotFound 等域异常
│   ├── trials/                      # 【临床试验域】clinical_trial / trial_changelog / clinical_result
│   ├── approvals/                   # 【监管审批域】regulatory_approval (openFDA / EMA)
│   ├── intelligence/                # 【情报与雷达域】evidence_doc / doc_entity_link / rd_event / LLM抽取 / 周报
│   ├── ingestion/                   # 【采集调度域】data_source / sync_run / L1-L3 异步采集器 / HITL导入
│   └── portal/                      # 【中文看板域】6 大页面视图路由 + Excel 流式导出
├── tests/
│   ├── conftest.py                  # 真实临时异步 SQLite + AsyncClient(ASGITransport) + overrides
│   ├── ingestion/
│   ├── trials/
│   └── api/
├── 数据信息源汇总.xlsx               # 已整理的公共数据库与行业公众号资源清单
└── README.md                        # 项目总体架构与开发指南
```

---

## 8. 抗癌药 MVP 行动路线与演进规划

避免一次性铺开全部 100+ 信源导致工程失控，采用**“4 周抗癌药 MVP 闭环 → 规模化检索与机制深化 → 全球多监管/专利/跨病种”**的演进路线。

### 8.1 近期核心：4 周抗癌药 MVP 行动路线（M0–M4）

```mermaid
flowchart LR
    M0["M0 FastAPI 骨架与异步底座<br/>(Day 1-2)<br/>uv/ruff · 领域分包 · Async DB · FTS5"]
    M1["M1 肿瘤试验 90 天增量流<br/>(Week 1)<br/>ClinicalTrials v2 · 快照Diff · 事件生成"]
    M2["M2 监管/靶点/文献异步富集<br/>(Week 2)<br/>openFDA/EMA · ChEMBL/UniProt/PubChem · PubMed"]
    M3["M3 六大中文看板与导出<br/>(Week 3)<br/>FastAPI+HTMX+ECharts · CSV/Excel导出"]
    M4["M4 AI 研判、周报与快讯<br/>(Week 4)<br/>LLM增量抽取 · 周报 · SEC/OrangeBook/HITL"]

    M0 --> M1 --> M2 --> M3 --> M4
```

* **M0：FastAPI 现代工程骨架与异步数据底座（Day 1–2）**
  * [ ] 初始化 Git 仓库、`uv init`、`pyproject.toml`（配置 `ruff`、`pytest-asyncio` 等核心依赖）。
  * [ ] 建立 `src/` 领域驱动骨架：`main.py`（`lifespan` 共享 `httpx.AsyncClient`）、`database.py`（`AsyncSession` + 约束命名 `MetaData`）、`alembic init -t async migrations`。
  * [ ] 完成核心表迁移：规范主档（`drug`、`target`、`bio_sequence`、`indication`、`organization`）、消歧枢纽（`entity_alias`）、临床审批（`clinical_trial`、`trial_changelog`、`clinical_result`、`regulatory_approval`）、通用文档与多态边表（`evidence_doc`、`doc_entity_link`、`rd_event`）、采集调度（`data_source`、`sync_run`），并同步创建 **SQLite FTS5 全文搜索虚拟表**。
  * [ ] 实现 `cli.py seed-sources`，按抗癌药白名单将 [数据信息源汇总.xlsx](./数据信息源汇总.xlsx) 导入 `data_source`；跑通 `/health` 异步测试与 `ruff check`。

* **M1：打通 `ClinicalTrials.gov v2` 近 90 天抗癌药增量流 + 快照 Diff（Week 1）**
  * [ ] 在 `src/ingestion/` 实现异步采集基类（共享 `AsyncClient` + `Semaphore` 限流 + 指数退避重试 + `sync_run` 断点记录）。
  * [ ] 实现 `ClinicalTrialsCollector`：限定肿瘤干预性试验（`INTERVENTIONAL` + 肿瘤条件），**首次采集锁定近 90 天更新**（支持 `--days` 参数覆盖回填历史）。
  * [ ] 在 `src/trials/service.py` 实现字段级快照 Diff，捕捉状态终止/暂停、阶段跃升、首次结果登记等异动写入 `trial_changelog`，自动触发 `L2_临床注册` 级 `rd_event`，并解析 `resultsSection` 存入 `clinical_result`。

* **M2：监管获批 + 靶点主档 + 医学文献异步富集（Week 2）**
  * [ ] `approvals` 域接入 **openFDA** 与 **EMA Medicines Data**（L2 官方每日 JSON 包），采集欧美抗癌药批准、孤儿药认定与适应症扩展记录，写入 `regulatory_approval` 并生成最高级别 **`L1_官方监管`** 获批事件。
  * [ ] `drugs` 域实现三层消歧漏斗（清洗联合用药与 `Placebo` 等背景词），使用 `asyncio.TaskGroup` 并发调用 **ChEMBL + UniProt + PubChem** 回填标准 ID（含 `pubchem_cid`）、SMILES/InChIKey 理化属性、靶点基因、MoA 与模态；未命中研发代号标为 `PENDING` 进入人工复核队列。
  * [ ] `intelligence` 域按重点 `NCT` 号与热药名接入 **PubMed** 摘要写入 `evidence_doc`（标识预印本）并通过 `doc_entity_link` 挂载实体。

* **M3：上线 6 大中文情报看板与数据导出（Week 3）**
  * [ ] 完善 `/api/v1/` REST 接口（全部使用 `Annotated` 依赖注入与校验链、完整 OpenAPI 文档注解）。
  * [ ] 上线 6 大中文看板：**全球概览（`/`）**、**重大突破与失败雷达（`/radar`）**、**抗癌药资料库（`/drugs` & `/drugs/{id}`）**、**临床试验追踪（`/trials` & `/trials/{nct_id}` 含 Diff 时间轴）**、**医学证据与终点分析（`/evidence`）**、**采集监控与人工复核台（`/admin`）**。
  * [ ] 检索全程走 SQL-first 聚合、`indication.path` 前缀查询与 **SQLite FTS5**；列表支持 `CSV / Excel (.xlsx)` 导出（`openpyxl` 经 `run_in_threadpool` 异步化）。

* **M4：AI 增量研判、自动化周报与精选资讯接入（Week 4）**
  * [ ] 仅对新增高价值事件（FDA 获批、III 期推进、试验终止、结果首次公布）调用 LLM 结构化抽取：生成中文要点摘要、重要度评级与 `OS / PFS / ORR / HR / 3级以上TRAE`。
  * [ ] 实现 `report weekly` 命令一键产出可溯源的《全球抗癌药研发情报周报（YYYY-MM-DD）.md》。
  * [ ] 接入 **SEC EDGAR**（L1 官方，美股肿瘤 Biotech 8-K 披露，标为 `L3_企业披露`）与 **FDA Orange Book** Bulk JSON（L2 官方包，轻量补齐化药专利到期日）。
  * [ ] 上线 **`/admin/import` 人工投喂与标准 RSS 接入器**，承接 T1 精选 12 个公众号（含增补肿瘤垂直号）与外部 CDE/会议快照（标为 `L4_媒体快讯`）。
* **M4.5：头部药企一手披露增强计划（Pharma Watchlist & IR RSS，增量迭代）**
  * [x] **Step 1（配置化监控清单）**：新增 `backend/config/pharma_watchlist.json`，统一维护美股头部药企（礼来、默沙东、阿斯利康、BMS、辉瑞、强生、诺华、艾伯维、安进、吉利德、Moderna、百济神州及核心 Biotech）与优先纳入的非美股/港股/A 股药企（**罗氏、第一三共、恒瑞医药、信达生物、康方生物、科伦博泰**）的标准机构名、SEC CIK、港/A 股代码、官方 IR/Newswire RSS URL 及优先级，消除硬编码。
  * [x] **Step 2（SEC EDGAR 升级）**：改造 `backend/src/ingestion/sec_edgar.py` 读取配置清单，支持 `--include-annual` 拉取 `10-K / 20-F` 年报管线与专利披露，支持单 CIK 容错并强化 `organization` 与 `evidence_doc` / `rd_event` 的自动关联。
  * [x] **Step 3（药企官方新闻稿批量 RSS 采集）**：新增 `backend/src/ingestion/pharma_news.py` 并复用 `backend/src/ingestion/importer.py` 现有 `sync_rss_feed` 能力，在 `backend/src/cli.py` 新增批量命令 `sync pharma-news`（支持 `--market` / `--company` / `--priority` 筛选），按肿瘤词典 + 药物别名库过滤噪音，写入 `evidence_doc`（标为 `L3_企业披露`）并绑定 `PUBLISHER` 机构关联。
  * [x] **Step 4（P2 扩展预留）**：新增 `backend/src/ingestion/hkexnews.py` 与 `cli.py sync hkexnews` 接入港交所披露易（HKEXnews）18A 肿瘤药企自愿性/审批/BD 公告；新增 `backend/src/ingestion/pipeline_reconcile.py`、`backend/config/pipeline_snapshot.example.json` 与 `cli.py report reconcile-pipeline` 实现财报季 Pipeline 快照低频季度对账流程（识别临床库未及时更新的管线终止、降期及静默移除）。
  * [x] **Step 5（测试与手册同步）**：在 `backend/tests/ingestion/test_pharma_watchlist.py` 及 `backend/tests/ingestion/test_m45_step4.py` 补充离线 Mock 单元测试（覆盖配置加载、市场过滤、机构建档、SEC 年报扩展、批量 RSS 容错/去重、HKEXnews 公告与 Pipeline 快照对账），并同步更新 `docs/USAGE.md` CLI 运维说明。
* **M5：AIDD 前沿引擎、靶点成药性富集与 A 股巨潮披露（已完成）**
  * [x] **AIDD Phase 1（100% RSS/RDF 文献引擎）**：新增 `backend/src/ingestion/aidd_papers.py` 与 `cli.py sync aidd-papers`（17 路 arXiv RSS 2.0 + bioRxiv/medRxiv RDF 1.0 + *Nature*/*J. Cheminformatics* RSS，全程不刷 REST API）；在 `backend/src/intelligence/ai_pharma.py` 建立 10 个 `AIDD_SUBTOPICS`、0–100 `score_aidd_paper()` 与非生物医药噪音排除词表；`importer.py` 扩展 RDF 1.0 解析并支持 AI 制药新闻保留。
  * [x] **AIDD Phase 2（Open Targets + TTD 靶点富集与工作台）**：新增 `backend/src/ingestion/opentargets.py`（对接 Open Targets GraphQL v4 回填 `ensembl_id`、肿瘤疾病最高关联分、`SM/AB/PR/OC` 可成药性与安全警示）与 `ttd.py`（支持 TTD `P1-01` 键值对及 TSV/CSV 离线导入）；新增 `GET /api/v1/targets` 与 `sync opentargets` / `sync ttd`；升级 `frontend/src/pages/TargetsPage.tsx` 为数据驱动靶点工作台。
  * [x] **AIDD Phase 3（AIDD 前沿 API 与工作台 `/aidd`）**：在 `backend/src/intelligence/router.py` 新增 `GET /api/v1/intelligence/aidd-papers`（含全库子方向/来源计数与多维筛选）；新增 `frontend/src/pages/AiddFrontierPage.tsx`（含「论文简报」「AI 制药动态与 BD」「开源基准与知识库」三栏视图）并接入侧边栏导航与单元测试。
  * [x] **国内药企公告与临床增量补齐（CNINFO + Pharma Web + ChiCTR）**：新增 `backend/src/ingestion/cninfo.py` 与 `cli.py sync cninfo`，将 `pharma_watchlist.json` 扩展至 12 家 A 股头部创新药企（恒瑞医药、百济神州、荣昌生物、君实生物、迪哲医药、百利天恒、艾力斯、贝达药业、泽璟制药、迈威生物、科伦药业、复星医药），过滤股会法律意见书/现金管理/回购/业绩说明会等噪音并抓取研发/获批/BD 公告；同步支持 `sync pharma-web`（6 家国内药企官网）与 `sync who-ictrp`（含 ChiCTR）。

### 8.2 中长期演进（Phase 2 & Phase 3）

* **Phase 2（机制深化与规模化检索升级）**：
  * **肿瘤突变与机制层接入（不拉取原始测序大文件，统一走“聚合 API / 轻量级汇总表本地化”模式挂载至 `target` 与 `indication` 主档）**：
    * **TCGA（真实患者队列）**：对接 GDC REST API（`api.gdc.cancer.gov`）直接获取按癌种 × 基因聚合的突变计数，并结合 cBioPortal API / UCSC Xena 轻量临床随访矩阵，本地计算各癌种患者人群覆盖率与生存预后（OS/DFS），服务适应症立项评估。
    * **CCLE / DepMap（细胞系与基因依赖性）**：定期同步 L2 Bulk 轻量汇总 CSV（`Model.csv`、`OmicsSomaticMutations.csv`、`CRISPRGeneEffect.csv` 及 PRISM/GDSC 药敏 IC50/AUC 表）至本地，支撑靶点敲除依赖性（合成致死）验证与临床前耐药预测。
    * **COSMIC（体细胞与耐药突变）**：本地化导入过滤后的 `CosmicMutantExport` 驱动突变频率表与 `CosmicResistanceMutations` 继发耐药突变映射表，支撑二/三代靶向药迭代覆盖谱评估与共享新抗原筛选（*注：商业化部署前需确认 Sanger 商业授权*）。
    * **ClinVar（致病性评级与伴随诊断）**：结合 NCBI E-utilities API 实时查询与 NCBI FTP 全量汇总表 `variant_summary.txt.gz` 本地化过滤（聚焦 `Pathogenic / Likely pathogenic` 肿瘤相关变异），服务精准临床试验入组标准与伴随诊断（CDx）关联。
  * **免疫表位、通路结构与学术会议扩展**：接入 `IEDB`、`Reactome`、`AlphaFold DB` 与 **ASCO/ESMO/AACR/ASH/SITC** 年会题录，上线**肿瘤靶点 × 癌种竞争热力图**。
  * **规模化架构升级**：当数据迈向百万级时切换 **PostgreSQL 16 + Meilisearch + pgvector + Arq/Celery** 异步任务队列。
* **Phase 3（全球多监管、专利悬崖与跨病种扩展）**：扩展中国 **NMPA / CDE**、**WHO ICTRP（含 ChiCTR）**、港交所 18A 披露及 `USPTO PatentsView / Lens.org` 全球专利家族；引入 **MMseqs2** 支撑抗体/ADC 生物序列相似度预警；将验证成熟的肿瘤底座横向复刻至自免、代谢（GLP-1）与 CNS 赛道。

---

## 9. 快速开始与使用文档

> 完整操作指南（包含 `.env` 大模型配置、分阶段采集与断点续传、六大看板使用、API 速查与定时任务脚本）请见：**[使用手册 (docs/USAGE.md)](./docs/USAGE.md)**。

```bash
# 1. 使用 uv 同步依赖并初始化虚拟环境
uv sync

# 2. 初始化环境变量并执行异步数据库迁移 (含 FTS5 索引)
cp config/.env.example .env
uv run alembic upgrade head

# 3. 按抗癌药白名单导入 数据信息源汇总.xlsx 至数据源注册表
uv run python -m src.cli seed-sources --file 数据信息源汇总.xlsx

# 4. 首次同步近 90 天肿瘤临床试验增量数据（或直接运行一键聚合 sync daily）
uv run python -m src.cli sync clinical-trials --days 90

# 4.1 一键同步全部在线高频信源（含临床试验/openFDA/SEC/HKEX/巨潮/药企RSS/AIDD文献/Open Targets）
uv run python -m src.cli sync daily --days 14
# 也可按需单跑 AIDD 文献、Open Targets 与巨潮公告：
# uv run python -m src.cli sync aidd-papers --min-score 35 --delay 1.0
# uv run python -m src.cli sync opentargets --limit 50 --delay 0.2
# uv run python -m src.cli sync cninfo --from 2026-01-01 --to 2026-04-30

# 5. 启动前后端开发服务 (backend/ 与 frontend/ 分终端运行)
cd backend && uv run uvicorn src.main:app --reload --port 8000
cd frontend && npm run dev

# 6. 运行后端与前端检查
cd backend && uv run pytest && uv run ruff check src tests
cd frontend && npm run typecheck && npm run lint && npm exec vitest run && npm run build
```

---

## 10. 合规与免责声明

1. **数据授权与合规采集**：本项目严格遵守各公共数据库的 Terms of Service、`robots.txt` 及 API 速率限制（如 NCBI E-utilities API Key 规范）；对于标注“学术免费/商业付费”（如 DrugBank、KEGG、COSMIC）或“需伦理审批”（如 UK Biobank、MIMIC-IV）的数据源，商业化部署前须取得相应授权或仅采用开放替代源。
2. **医疗与投资免责**：平台整合之临床数据、文献摘要及 AI 生成解读仅供生物医药科研、立项调研与行业信息参考，所有结论均需溯源核对原始官方文件，**不构成任何临床诊疗建议或二级市场投资建议**。
