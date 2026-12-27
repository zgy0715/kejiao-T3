# 数据契约 1.0

适用工程版本 0.2.0 至 0.7.4。契约版本独立于软件版本。每条记录显式填写 `record_type`、`schema_version: "1.0"` 和 `course_id`。解析时拒绝未知类型、未支持的版本和额外字段。迁移旧数据时需显式转换并保留原始输入。

0.6.0 使用 merged Snapshot、Comparison 和 Review 记录。[研究分析包](RESEARCH.md)分别保留两个来源文件及其局部 Concept、Mapping。融合追溯通过来源快照和来源记录 ID 解引用。候选 ID 由比较 ID 和规范键生成，沿用 relation 前缀。Review.page_ids 沿用 asset 引用，页号和具体引文在复核检索清单和 Evidence 中保存。

0.5.0 的[分源试跑文件](SOURCE_GRAPHS.md)使用 `records` 数组保留 1.0 记录，另附计数和过程诊断。完整文件使用 graph verify，单独取出 records 时可使用 validate。

## 试用

在 system 目录执行以下命令。命令不要求启动 Flask、初始化目录或配置模型。

```powershell
.\.venv\Scripts\python.exe -m kg_pipeline validate .\schemas\examples\subtitles.json
.\.venv\Scripts\python.exe -m kg_pipeline schema
```

第一条命令读取[合成字幕样例](../schemas/examples/subtitles.json)，输出 `OK: 3 records, links checked`。可将该文件复制到被忽略的 data 目录，改动一条引文或时间后再验证。原样例中的文件路径与摘要仅用于程序测试。

| 输入 | 检查范围 |
|---|---|
| 单个 JSON 对象 | 类型、必填字段、课程命名空间和记录内部约束 |
| 非空 JSON 数组 | 逐条校验后按照 ID 建索引，检查重复主键和下述跨记录规则。数组顺序不影响引用 |
| [正例集](../schemas/examples/valid.json) 和 [反例集](../schemas/examples/invalid.json) | 按记录类型索引的独立测试用例。取其中某个值作为单条输入，整份字典不属于业务记录或关联数组 |

validate 返回 0 表示通过，1 表示违反契约，2 表示无法读取或 JSON 格式错误。UTF-8 文件可以带 BOM。重复 JSON 属性、NaN 和 Infinity 视为输入错误。校验只读输入文件，不根据记录中的路径打开课程文件。

## 记录目录

| 模块 | 记录 | 重点 |
|---|---|---|
| materials | Asset、LectureMap、Scope | 原件与预览、讲次、教学段、页段、覆盖和用途 |
| materials | Chunk、Evidence | 清洗文本、原文摘录、页码和字幕条目 |
| runs | Run、Request、Attempt、Decision | 实验组、独立轮次、采纳的尝试与判断票 |
| graph | Mention、Mapping、Concept、SourceConcept、Relation | 原始提及、归名、讲解与引用角色、规范关系 |
| publication | Snapshot、Comparison、Review、Release | 来源与融合快照、差集、复核状态及发布引用 |
| learning | LearningCard、FactBlock、Demonstration、Answer | 摘要、课程事实、程序演示和回答回退 |

[JSON Schema](../schemas/records.schema.json) 使用 Draft 2020-12，顶层按 record_type 分派，具体定义在 $defs。Pydantic 模型是维护入口。JSON Schema 可供外部程序检查结构，涉及计算、跨字段或跨记录的约束需调用 Python 接口。

## Python 接口

```python
import json
from pathlib import Path
from kg_pipeline.contracts import validate_record, validate_bundle, relation_key

examples = json.loads(Path("schemas/examples/valid.json").read_text("utf-8"))
asset = validate_record(examples["Asset"])
records = validate_bundle(json.loads(Path("schemas/examples/subtitles.json").read_text("utf-8")))
key = relation_key("concept:ds:b", "contrasts", "concept:ds:a")
assert key == ("concept:ds:a", "contrasts", "concept:ds:b")
```

校验失败抛出 ValueError 或其子类。返回的模型用 `model_dump(mode="json", by_alias=True)` 转回持久化结构。记录未经校验不得进入后续步骤。

- `stable_id(kind, course_id, identity)` 通过规范 JSON 序列化和 SHA-256 生成“类型:课程:摘要”。输入采用稳定的登记键，避免把可修改的显示名称当作身份。手工登记的 ID 也支持同格式的简短后缀。
- `relation_key(head, kind, tail)` 仅对 contrasts 排序。contains、prerequisite 和 applied_in 保留方向。先冻结名称映射，再传入两个规范概念 ID。
- `count_votes(runs, occurrences)` 接收同一组、同一来源的三份完整 Run 字典及一个规范断言出现的运行 ID，返回不同轮次数。重叠片段和重试不增加轮次。调用方须先按对象、来源和统计范围分组。
- `judgment_ids(**fields)` 根据实验、范围、阶段、对象、实际输入摘要、有序证据 ID、策略、模型及配置生成一个判断 ID 和三个请求 ID。input_hash 应覆盖送审原文、输入版本与条件，config_hash 应覆盖模型参数。重试保留原请求 ID。可执行示例见[判断键测试](../tests/test_lineage.py)。

## 关联校验与阶段边界

1. 预览关联 PPT，片段关联可用原件。页码从 1 起，原文位置以单页或单个字幕条目为基准，按 Unicode 码点从 0 起左闭右开。时间使用整数毫秒。source_spans 保存原始摘录，text 允许清洗。多段 quote 按引用顺序连接原文字串，不自动插入分隔符。模糊定位仍须保存命中的原句，得分不得低于 0.70。范围锚点不能充当有效引文。
2. 关联数组检查请求、尝试和判断的相互归属。一个已完成请求只能引用一次成功、未命中缓存的尝试。阶段 3 再处理实际调度、计费、原子采纳与恢复。仅靠记录无法证明真实发生过独立网络调用。
3. 关系必须指向存在的概念，所引证据与运行必须同源。融合快照通过 input_snapshot_ids 关联来源；provenance 按对象保留各来源的运行和证据。两个来源的票数不能相加。
4. 比较必须绑定一对已完成的最终分源快照，覆盖均为 complete，核对范围、章节、映射、策略、模型、配置与实验组。学习发布允许单源融合。试跑清单不能直接充当正式发布。这里检验元数据，后续发布模块负责检查内容哈希、冻结文件和原子切换。
5. 学习卡引用同概念、同视图的已核验内容块。课程原话按证据逐字核对。问答回退清空生成文本，复核须对应差集候选。

关联数组用于验证局部处理结果。章节、教学段、历史版本、外部映射与部分审计引用可来自独立清单，暂不要求全部随数组提供。校验通过不代表已核实真实课程资料、视频校时、教学语义或正式发布资格。

## 学习内容的现行约束与设计缺口

Phase 7.5.3A 的 graph-6 在分源快照审计中增加独立版本 `structured-proof-1` 对象凭据，绑定原件摘要、对象路径、片段范围及解析内容摘要，配合原文 Evidence 1.0 使用。对象派生内容、待核细节及限定条件轮次各自保留来源和状态。现行 22 类记录及生成的 1.0 JSON Schema 继续适用；[结构化接入与回放规则](STRUCTURED_EXTRACTION.md)说明新增审计字段及正式成图条件。

Phase 7.5.3C.1 的独立取证在原有快照审计中绑定选择规则版本，分别登记名称、主讲解及补充证据的连续原文位置和本轮局部提及编号。它们独立引用 Evidence 1.0，不合并不相邻的原句，具体要求见[独立取证](INDEPENDENT_EVIDENCE.md)。

Phase 7.5.3C.2/C.3 沿用这些原文契约及原三轮 Run 身份，通过各独立 Request 区分两类抽取。快照 `extraction_receipts` 保存每个请求的对象覆盖、待核原文及表格定位和复算凭据，端点引用只在自身请求内有效。[对象覆盖与独立关系抽取](EXTRACTION_COMPLETION.md)定义复验规则。

[记录定义](../kg_pipeline/contracts/learning.py)和[跨记录检查](../kg_pipeline/contracts/bundle.py)描述可接受的数据。[现有发布器](../kg_pipeline/portal/cards.py)只生成原文块。读取旧发布时保留其原有类型和版本。

| 对象 | 1.0 可表示或检查 | 后续发布前还需验证 |
|---|---|---|
| 原文块 `quote` | 关联概念、来源快照与证据，文字须与按序拼接的引文一致 | 摘录是否足以讲清所选问题，能否准确定位命中处 |
| 改写块 `fact` | 可存条件、证据与判定引用，已核验事实须有判定依据 | 逐条校验三张独立有效票、支持原句和条件。仅有判定 ID 不足以证明语义通过 |
| 演示块 `demo` | 关联演示记录，保存规则依据、输入、步骤、预期结果和验证器版本 | 按规则复现每步和展示终点，核对版本与执行结果 |
| 学习卡 | 引用同概念、同视图的已核验块 | 摘要、比较列及依赖内容随事实失效同步撤下 |

[教学内容设计](TEACHING_CONTENT.md)要求关系说明能指向规范关系键、通过的条件组及来源证据。现有内容块以概念为主体，尚无独立的关系讲解契约。实施前明确引用结构、版本兼容与迁移测试，禁止向 1.0 记录直接塞入未声明字段或把生成文本存作原文。

## 更新契约

修改模型后，在 system 目录通过 Python 重新生成 UTF-8 文件，再运行回归。测试会将生成结果与仓库文件比对，并逐类检查正反例。

```powershell
.\.venv\Scripts\python.exe -c "from pathlib import Path; import json; from kg_pipeline.contracts import record_schema; Path('schemas/records.schema.json').write_text(json.dumps(record_schema(),ensure_ascii=False,indent=2)+chr(10),encoding='utf-8',newline=chr(10))"
.\scripts\check.ps1
```
