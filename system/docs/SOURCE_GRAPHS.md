# Phase 4 分源构图与自验

## 0.7.3 提示方案与回放

本地配置的 prompt_version 可选 graph-1（原版）、graph-2（逐字引用）、graph-3（编号引用）。第三种方案按句末标点和换行编号，模型返回闭区间，程序从同一片段恢复原句和偏移。名称未出现、范围越界或引用不完整的结果不能采纳。判断阶段在本次请求内使用短编号，并恢复完整证据 ID。首试结构通过和最终采纳均不表示语义正确。

graph run 与 graph replay 均支持 `--relation-prompt direction-2`。它只改变关系核验，明确大类到子类、整体到组成的方向，区分属性与组成。省略该参数时沿用原版。重放必须匹配构图时选择的版本，不混用不同规则的来源做对比。诊断重算沿用所选抽取配置与来源的关系核验规则。

已有试跑账本时，将 KG_DATA_DIR 指向对应数据根，使用当时的配置与冻结向量执行下列离线检查。

```powershell
& .\.venv\Scripts\python.exe -m kg_pipeline graph replay --config $config --lexicon $lexicon --relation-prompt direction-2
```

确认原版与修订版的同义和讲解任务号一致、关系任务号不同。覆盖不全时仅保留描述性统计。试跑索引与核查见[网页自验](WEB.md)。

## 分源构图

工程版本 0.7.4，对应 FR03、FR04 和 FR10。一次处理一个课程、一个范围。构图不会切换发布指针。所有命令从 system 目录执行。

## graph-5 候选校验与离线重新验收

Phase 7.5.3A 按作者确认增加 [graph-6 结构化证据接入设计](STRUCTURED_EXTRACTION.md)，保留 graph-5 及历史结果。新版按同一具体限定条件核查独立抽取轮次，再执行三次语义判断；结构截断及补充候选单独记录。

Phase 7.5.3C.1 [graph-6.2 独立取证](INDEPENDENT_EVIDENCE.md)按本轮提及局部编号解析端点，主讲解或细节不合格时保留合法的独立名称证据；仅本轮有效的完整主讲解记录参与 K 计票，关系和条件按原 `source-2` 策略判断。

Phase 7.5.3C.2/C.3 [graph-6.3](EXTRACTION_COMPLETION.md)每片段执行讲解和关系各三轮独立请求。其中关系端点属于本条关系请求，关系仅凭这三轮记录计票。对象覆盖及表格复算保存待核凭据，条件、方向、共识引文与三次独立语义门槛继续采用 `source-2`。

Phase 7.5.3D [graph-6.4](EXTRACTION_QUALITY.md)将关系回复改为紧凑数组、单一名称锚点与明确连续原文范围，保持独立两类请求及 `source-2`。旧版本与原有分源快照继续支持复验。

Phase 7.5.3E [graph-6.5](EXTRACTION_CONTEXT.md)优先呈现已经冻结的完整 D 区间，在关系当前请求中允许把实际选中的相邻原文锚点合并为连续证据。单源部分覆盖的定向诊断试跑使用独立范围身份，仍按每源各三轮及独立语义判断构图。

同阶段 `graph-6.6` 为连续课堂讲解提供明确的后继原文选择，`direction-4` 核验实际组成及其原文限定条件。三个目标关系及课堂独立讲解通过定向真实核验，旧判断独立保留。

Phase 7.6.2 [正式构图](FORMAL_GRAPH.md)引入 `graph-6.7` 至 `graph-6.10` 和 `direction-5`、`direction-6`。新版归名依据已通过三票标准的直接同义判断构建保守子组，必要时独立补核组内缺失名称对。`graph-6.10` 的原文名称锚点、连续词对和条件编号、候选审查记录及方向规则均可离线复验，候选本身不参与计票。`frozen-learning-2` 支持学习发布的部分资料覆盖，正式双源比较仍要求两源完整。

编号引用的 graph-5 使用名称端点。顶层必须是含 `items`、`relations` 两个数组的严格 JSON 对象。每个知识点、细节与关系分别检查字段类型、角色/关系枚举、编号和原文位置。非法候选保留原始数组位置、内容及拒绝原因，有效候选继续进入后续独立语义核验。非空回复无有效知识点时仍整体失败。已拒绝的端点不会因关系出现而生成知识点。

对于已停止的 graph-5 任务，可先使用同一配置、范围和定位映射预览原始失败响应的重新验收，再显式采纳。使用本机 `--inputs` 时文件需含 `bundle` 和 `offsets`，也可以沿用 prepare 输出或 `--scope`。命令无网络发送入口。

```powershell
& $python -m kg_pipeline graph revalidate --inputs $inputs --config $cfg
& $python -m kg_pipeline graph revalidate --inputs $inputs --config $cfg --apply
```

只为尚未采纳的原请求选择最早通过校验的真实回复。原始 Attempt、账本和被拒绝的文件保留，Request 的 `revalidation` 登记策略版本、复验时间、文件及内容摘要、拒绝候选数与结束状态。新版记录要求供应商正常结束且无工具调用。旧记录没有结束状态时，要求独立供应商请求凭据、已返回用量、未达到输出上限、完整严格 JSON，以及可复现的候选字段校验错误和至少一项可定位知识点，同时登记 `legacy_unrecorded`。这些旧记录的结束状态无法补证。离线采纳沿用同一请求、来源和轮次，不新增模型尝试、模型票或费用，原首试采纳率保持原口径。原始失败记录的成本仍计入使用量。重复复验不会替换已采纳响应。

完成全部独立请求、归名、讲解及关系核验后才生成最终分源图。候选结构通过只表明可追溯输入，仍需核查概念及关系语义。

## 复核后冻结单章范围

默认读取 trial。learning 和 experiment 必须使用 `--scope`，不能从试跑文件改名发布。先按[章节核查](CHAPTER_AUDIT.md)逐项复核，另存本机选择文件。下面只展示字段，保留未确认状态。

学习范围允许已经明确核实的部分覆盖源，并按 `frozen-learning-2` 登记新的范围身份；未确认的来源或资料仍不得加入。正式实验仍要求两源完整。使用 `graph estimate/run/replay --structured-report <结构化报告> --name-hints <本机课程术语JSON数组>` 可选提供先前原样术语，在 graph-6.8 至 graph-6.10 中仅为当前原文实际命中的名称生成候选。估价、执行和回放使用同一冻结结构输入及提示版本。

```json
{
  "course": "ds", "chapter": "ch05", "dataset_version": "准备版本",
  "segments": ["原教学段编号"], "purpose": "experiment",
  "coverage": {"ppt": "unknown", "sub": "unknown"},
  "confirmed": false, "checked_on": "2026-12-21",
  "basis": "待核实授课边界、字幕空档和课件取舍", "development_overlap": true
}
```

各讲段须属于同一章，重复选段、版本不符、页段缺正文或未确认均拒绝。完整来源才参与构图，实验须两侧完整。学习可只用一侧，缺失侧保留实际覆盖状态。若开发内容有重合，development_overlap 必须为 true。直接共享页会被自动检查，间接重合、内容复述和实际覆盖仍需人工核对。独立留出须另做准备和全流程重算。

使用独立的 experiment 名称，检查分源工作量。run 和 replay 可用同样的范围、原件根目录和计划参数。估价不会授权外发。

```powershell
.\.venv\Scripts\python.exe -m kg_pipeline graph estimate --scope data/manifests/scope.local.json --config configs/model.local.json
```

快照保存在 data/snapshots 下对应的 trial、learning 或 experiment 目录。按实际来源写入 ppt.json 和 sub.json。下文的示例使用试跑用途。

## 五分钟离线自验

无需联网、密钥和真实课件。以下命令使用虚构的标记法和分箱法，模拟响应、向量、价格和 token 用量均为测试数据。

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m kg_pipeline graph demo --limit 7
$demo = (& $python -m kg_pipeline graph demo | ConvertFrom-Json)
$demo.jobs | Select-Object stage,planned,accepted,attempts
& $python -m kg_pipeline graph verify $demo.graphs.ppt.path
& $python -m kg_pipeline graph verify $demo.graphs.sub.path
& $python -m pytest -q tests/test_graph_build.py tests/test_graph_cli.py
```

首次在空账户执行限量命令，6 次抽取和 1 次同义判断后暂停，返回 1。继续后共 18 个独立请求，含 6 次抽取、3 次同义判断、6 次讲解核验、3 次关系核验。再次执行时跳过已采纳请求。完整任务返回 0，缺票、等待向量、限额或中断返回 1，输入、配置或文件错误返回 2。

| 合成来源 | 独立讲解 K | 引用 R | 结构节点 V | 最终关系 E | 涉及引用的边 |
|---|---:|---:|---:|---:|---:|
| ppt | 1 | 0 | 1 | 0 | 0 |
| sub | 1 | 1 | 2 | 1 | 1 |

课件把标记法与贴签法归为一项。字幕独立解释分箱法，标记法只作为应用关系的起点。字幕的讲解数保持为 1。测试判断由固定响应驱动，只能说明程序能执行判定规则。

## 本地候选包与费用

```powershell
& $python -m kg_pipeline graph estimate --config .\configs\llm.example.json
```

默认核对 prepare 指针、trial.json 和 offsets.jsonl 的摘要。显式 --bundle 只适用于原文字串顺序拼接即为正文的自带定位样例。清洗过的材料使用 prepare 输出，Python 调用也可传入以 chunk_id 索引的 offsets。估算不请求提供方，不创建任务。未提供价格或可靠输入上限时费用为 null。--workload 可附加已知候选数，格式见[模型调用](MODEL_CALLS.md)。每个同义对、达到门槛的讲解概念、稳定键下的每组条件各增 3 次请求，再乘允许的尝试次数。失败重试也可能计费。

### 有授权后才执行的步骤

首讲已完成一次授权范围内的真实试跑。新增范围或改变付费方案前，须重新核对材料授权、脱敏范围、模型、端点、价格、计费上界及账本，向作者说明发送范围与预计费用并取得确认。下列 run 命令有发送文字和产生费用的可能。先按[调用准备](MODEL_CALLS.md)建立本地配置，核定本讲单独预算。在线执行必须显式加 --online，零预算或缺少价格不会发送请求。所有阶段共用同一个账户。正式模型与模拟账户分离。

```powershell
$cfg = '.\configs\llm.local.json'
$lex = '.\configs\graph.local.json'
& $python -m kg_pipeline graph estimate --config $cfg
# 以下两条会按预算发起外部请求
& $python -m kg_pipeline graph run --config $cfg --online --limit 1
& $python -m kg_pipeline graph run --config $cfg --online
```

不指定 --lexicon 时，完成抽取即以 needs_vectors 暂停，terms 指向 data/mappings 下的本地术语清单。清单只供本地编码，禁止把整份清单发给抽取或语义核验模型。用选定的本地语义编码器生成规范名称的向量，并保存以下结构。示例中的二维向量仅说明格式。

```json
{
  "model": "fixture", "revision": "1", "tokenizer": "whole",
  "vectors": {"标记法": [1, 0], "贴签法": [1, 0], "分箱法": [0, 1]},
  "aliases": {"标记法": ["贴签法"]},
  "features": {},
  "character_threshold": 0.7, "cosine_threshold": 0.8, "neighbors": 5
}
```

向量由本地文件输入，程序不下载模型。记录实际模型名、修订号和分词方式。缺词、零向量或同源维度不一致会报错。features 可按标准术语登记 required 特征短语数组和 distinction 排除相近概念的依据。未点名时须提供匹配标准词的向量。阈值和近邻数是试跑初值，须在真实试跑后冻结。

```powershell
# 根据已选择的提示版本核对送审范围和费用，获准后执行剩余的语义判断
& $python -m kg_pipeline graph run --config $cfg --lexicon $lex --online
# 以下命令只回放已采纳响应，可在本地重建验证文件
& $python -m kg_pipeline graph replay --config $cfg --lexicon $lex
```

用 llm status、llm cancel 加各阶段 job_id 查询或取消。原命令恢复未完成项。自动重试耗尽后，原 run 命令加 --request-id 和失败请求 ID，只补该项一次。中断或缺少三票时保留检查点，整批不写新快照。config 中的候选提示词由 graph 的版本化模板替代。更改抽取提示词、输入版本、模型或参数会重做抽取。仅调整本地向量或同义规则会复用兼容抽取，重建映射与核验。

## 判断与证据

1. 抽取模型请求只携带当前来源正文。输出保存知识点和关系，属性及步骤也需定位原句。编号和端点的输出格式由提示版本确定，graph-5 使用名称端点及句子编号。完整字段见 [extraction.py](../kg_pipeline/graph/extraction.py)。
2. 引用须精确定位清洗文本，并通过映射还原原字、页码和字幕时间。graph-5 对非法候选逐项记录拒绝原因，顶层无效或非空回复经校验后没有有效知识点时整份失败。原始失败回包及其合法重新验收凭据分别记录，见本页的离线重新验收说明。位置相同的证据去重，字幕时间在视频校准前作为字幕位置使用。
3. 名称按 NFKC、大小写折叠和去空白规范化，保留有意义的符号。未点名讲解只接受唯一满足全部冻结特征的词条，再核验归名依据。词典、字符相似度和本地向量都可提供候选。graph-1 至 graph-3 按来源判断同义，graph-4 和 graph-5 对当前范围共用一份课程身份映射，同义判断可提供两端各自的原句。每对独立判断三次，至少两次 same 且无 different 才合并。有冲突的传递簇分开记录，优先保留登记主词并保存重定向。两个来源的讲解和关系继续使用各自原文和轮次。
4. 按完整的三轮抽取去重，普通提及不计讲解票。只有 contrasts 对端点排序。关系两轮出现即保证两端在相应轮次均有引用。自环排除。同一运行的重复、重叠片段和重试不增加票数。先按键筛稳定性，再按条件分组核验。
5. 讲解和关系分别取得三次判断。两票以上支持且无矛盾才通过。每张支持票须引用送审原句。试跑保守地只展示至少两张支持票共同选中的原句，若无共同原句，记为 no_consensus_quote。讲解还须至少两轮抽取能回指通过的原句。最终边的未讲解端点只进入 R。独立讲解可作为孤立点保留。属性和步骤只作候选保存，不作为已核验的学习卡事实。

## 分源结果如何用于讲解

按来源交付独立讲解集合 K、仅引用端点集合 R、最终关系及通过的条件组。讲解判断有支持票时仍需核对共识证据和抽取轮次。一个来源的 K 不能补足另一个来源的 R。重复出现在课件与字幕中的同名词也需要确认课程内身份。

教学层可以按原句位置追查属性或步骤的遗漏。细节候选、拒绝记录和待复核标注用于诊断，不能绕过上游计票或直接发布。关系解释需回到边本身的同源证据，不能只引用两个端点各自的定义。详见[教学内容设计](TEACHING_CONTENT.md)。

## 文件和程序接口

- `kg_pipeline.graph.extraction_plan(bundle, config, offsets=None)` 生成 Phase 3 兼容计划。`build(bundle, config, lexicon, data, send=None, *, offsets=None, limit=None, request_id=None, progress=None)` 返回状态、各任务摘要及双源结果。send 省略时只读取本地任务。调用方用 Lexicon.model_validate 解析本地向量文件。
- data/runs 下每项都有独立请求键和尝试账本，保存系统提示词、输入摘要、判断对象、模型参数与响应。每个阶段的费用按任务核算，账户累计数不能跨任务重复相加。
- data/snapshots/trial/摘要 下的 ppt.json 和 sub.json 先在临时目录分别验证后一起写入。重建遇到同名不同内容会停止。graph verify 核对契约、引用、内容摘要和快照身份，不证明教学语义真实。
- records 是契约 1.0 关联数组。Concept 和 SourceConcept 给出最终节点，Relation 为最终边。讲解正文按 SourceConcept.evidence_ids 回查 Evidence.quote。引用节点的证据来自通过的边。Decision 保存各票与理由。Mention、Mapping、Run、Request、Attempt 可追溯归名及采纳过程。
- audit 保留原始角色、候选细节、归名前后端点、逐轮依据、条件组送审输入、冲突和拒绝原因。stages 与 stage_counts 分列 raw、stable、located、verified、final 的规范关系键与数量。无效定位在请求采纳前已隔离，所以 stable 与 located 一致。counts 只计最终图。禁止将两源的票或审计记录混作联合判断。

## 2026-12-19 本地验证

Windows、Python 3.13.3，执行 ` .\scripts\check.ps1`。后端 70 项测试通过，其中新增 18 项。TypeScript、Vite、doctor 和 uv 离线锁检查通过。浏览器在本地回环地址显示 PHASE 4、v0.5.0 与就绪状态，重新检查成功。合成图的两份快照已分别校验。

本地一讲以固定空响应做调度演练。54 个片段，第一轮后暂停并恢复，共 162 个不同请求，再次执行零新增。按最多两次重试，基础抽取上限 486 次尝试、1,990,656 个输出 token。未提供真实单价，未估出人民币金额。未向外部模型发送材料，未产生 API 费用。真实模型与向量质量、真实一讲完整三轮、教学语义和费用均待验。融合和研究统计留到 Phase 5。
