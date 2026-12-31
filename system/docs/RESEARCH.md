# Phase 5 图谱融合与研究分析

工程 0.7.4，规则 research-1。输入为[最终分源快照](SOURCE_GRAPHS.md)。命令从 system 目录执行。[网页入口](WEB.md)可读取校验后的研究包。只有 research review 同时显式指定在线模式与匹配的任务编号才可能发起请求。

## 教学展示与研究计数

研究输入只取所选范围内通过校验的分源快照和映射。课程总览折叠节点、选择代表性跨章联系、隐藏待核讲解时，研究分母和原始票据保持不变。当前查找全章试跑覆盖为 `partial`，只供查证与诊断，不形成正式双源比较结论。

例如，两种算法各自有同一条件下的性质依据，学习页可以并排呈现并分别引用。只有同源原文支持两者的比较且通过构图规则，才计为该来源的对比边。并排生成的表格、历史图、教学改写、演示与问答均不新增研究关系，不参与差集或 X01 计票。教学核验另按[教学内容指标](TEACHING_CONTENT.md)报告。

## 回顾性分章复算

Phase 7.6.4B 作者选择回顾性分章复算，研究范围限定为事先确认的课件文字页及相应字幕材料。按章保留历史同一模型、提示规则、候选词表、独立抽取三轮及冻结名称身份，再根据入选片段重建同源稳定候选；语义判断输入正文完全一致时复用其真实原始判断，改变的对象使用新范围独立三次核验。冻结词表中的别名仅作为名称标签，原文证据自身与支持轮次必须属于所选范围。课程层汇总采用独立验证的跨章身份，并单列只使用范围内身份依据的敏感性结果。

`kg_pipeline.research.historical_projection` 接收一章的两份已验证 graph-6.10 来源快照、已选片段 ID 和历史账本根目录，重放精确原始票据，输出各源已核验的投影、待补判断、来源及独立原始请求凭据。可显式启用 `frozen_names` 以保留已经验证的原术语标签。投影接口状态为诊断，全部待核组回放通过后，由回顾性方案生成独立研究身份、本机分析、指标、关系及字幕独有候选导出。原标准研究 `analyze` 继续按同一冻结范围的完整双源快照契约运行。回顾性研究的结论描述所选材料范围，课程完整缺录和开发材料重叠单独披露。

## X01 独立复核预算

在已校验的双源比较目录上运行以下离线估价。结果列出差集大小、可判定对象数、候选课件页、三票请求数、重试上限、金额及任务编号。没有可送审对象时不生成请求。核查端点名、别名、字幕条件及检索页原文后再决定是否允许外发。

```powershell
& .\.venv\Scripts\python.exe -m kg_pipeline research review $directory --config configs/review.local.json --estimate
```

默认不加选项时只生成本地待核记录或回放。获批后才可使用 `--online --job <估价的 job_id>`，可用 `--limit 1` 限制本轮处理的请求项数，单项仍可能重试。凭据只读取 KG_REVIEW_API_KEY，不能回退到抽取密钥。提供方须与抽取方不同，名称检查不能代替人工确认服务独立性。单独核实费率、账户预算、服务地址和许可。任务编号绑定比较、检索结果及模型配置，预算本身仍由本机配置和账户账本限制。在线运行有缺票时返回 1，可用同一计划续跑。不会自动发布或覆盖原始差集。

## 离线自验

```powershell
$python = '.\.venv\Scripts\python.exe'
$demo = (& $python -m kg_pipeline research demo | ConvertFrom-Json)
$demo.comparison.metrics
$demo.summary
& $python -m kg_pipeline research verify $demo.directory
Import-Csv (Join-Path $demo.directory 'candidates.csv')
& $python -m pytest -q tests/test_research.py tests/test_research_cli.py
```

演示使用虚构材料、固定响应和测试费率，运行完整的分源构图与模拟复核。重复执行复用已采纳结果。演示的关系有意安排了反向、条件不同和语义拒绝等情况。

| 可手算的量 | 课件 | 字幕 |
|---|---:|---:|
| 独立讲解 K | 2 | 2 |
| 仅引用 R | 1 | 2 |
| 结构节点 V | 3 | 4 |
| 稳定关系 | 4 | 4 |
| 最终关系 E | 3 | 4 |

- 两侧有 1 个共同独立讲解，讲解并集为 3。最终关系交集为 2，并集为 5。两项 Jaccard 分别为 1/3 和 2/5。
- 字幕独有候选为 2 条，占字幕最终关系 2/4。其中一条应用关系在课件中达到稳定门槛，但未通过语义核验。稳定阶段差集只有 1 条。
- 两条候选分别属于先修与应用。先修方向相反时两条原边都保留。一个候选两端主章明确，另一个候选含归属未知的引用端点。模拟 X01 的两条结果均预设为当前课件文本未检出支持。以上数字只用于验证程序。

再用原有部分覆盖样例检查拒绝比较。

```powershell
$source = (& $python -m kg_pipeline graph demo | ConvertFrom-Json)
& $python -m kg_pipeline research analyze --ppt $source.graphs.ppt.path --sub $source.graphs.sub.path
& $python -m kg_pipeline research analyze --ppt $source.graphs.ppt.path
```

第一条分析返回 incomplete_coverage，单源返回 missing_source。均保留可用节点和边，comparison 为 null，不能据此推断另一来源未讲授。命令成功返回 0，recount 仍缺判断时返回 1，输入、配置或校验错误返回 2。review 的执行状态和判定结果在 summary 中分列。

## 文件与核查

默认写入 data/snapshots/research/摘要。切换 KG_DATA_DIR 后使用对应数据根。写入前重新计算各文件并比对，再将临时目录整体改名。重建时遇到同名不同内容会停止。verify 从目录内的来源副本重算并逐字节比对，使用创建时的工程版本和规则复算。不要修改结果目录。

| 文件 | 内容 |
|---|---|
| ppt.json、sub.json | 已提供的来源快照副本。保留原件登记、片段、证据、映射、运行与核验记录 |
| analysis.json | 版本、覆盖、融合快照、节点、关系、可比性、统计、原始候选与开发抽样 |
| metrics.csv | 比较 ID、融合快照 ID、指标路径和数值。无分母时写 null |
| edges.csv | 按来源及条件展开的明细，可由 evidence_ids 定位原文。行数可能大于规范边数 |
| candidates.csv | 最终差集、规范端点、类型、跨章状态、课件排除原因和字幕证据 |
| types.svg | 与主表共用数据的关系类型数量图，标记试跑和比较或快照 ID |

复核结果另写 data/runs/x01-results，派生诊断另写 data/runs/recounts。三者均不切换发布指针。结果含原文、路径及研究数据，仅留本机。verify 核对主分析包，复核记录另按任务键回放。

## 融合与统计口径

1. 检查快照身份、内容摘要、契约和每轮请求清单。只接收同课程、同范围、映射与策略兼容的最终来源图。别名按冻结重定向解析，不自动猜测跨源同义。遇到循环、相互矛盾的重定向或需要合并同源两个身份时，回到分源阶段重新归名和计票。
2. 节点按身份合并，任一来源独立讲解即可保留讲解入口。两侧仅引用时保持引用。边按规范键去重，只有对比对称。条件和引文逐源保存，多类型和方向相反单列为潜在冲突，不自动选择先修路径。provenance 指向原快照、来源记录、各自的轮次及原句。
3. 两源覆盖均为 complete，且章节、配置、实验组、模型、提示词和数据版本一致时才计算差集。主表比较最终规范键，stable_diff 单列稳定阶段。shared、ppt_only 和 subtitle_only_candidate 只表示图谱检出情况。
4. 讲解重合度只用 K，边重合度用 E。每节点关系量为 E/V，总度均值为 2E/V，入度和出度均值仅使用有向边。包含深度先压缩强连通分量再求最长路径边数，同时报告成环分量与节点数。空图深度为 null，有节点无边时为 0。
5. 主章采用保守的试跑规则。只取两源已核验讲解的章节集合，唯一时确定主章，多章或缺少讲解时待定。普通提及不参与。跨章分母排除未知，另报多归属、缺归属及两端章节集合不相交的保守口径。候选与共同边的跨章率差按百分点报告。类型构成以全部候选为分母，同类型独有率以对应类型的字幕边为分母。
6. 稳定性从原始提及和轮次重建，给出三对 Jaccard、出现一至三轮的键数。原句定位率的分母是成功采纳响应内的去重候选。请求阶段即被隔离的坏响应另计失败。调用量、失败、重试、耗时和 token 按阶段统计。新分源快照记录实际记账和待核金额，旧版缺项为 null。合成用量和金额均无账单含义。
7. inspection 使用固定种子 20261219，各来源按类型抽取至多 50 条稳定边，候选按类型与跨章状态分层。证据按来源文件回查。抽样是开发清单，未进行人工标注，不计入自动指标。

## 复核与派生范围

```powershell
# 使用已有的本地配置，只读取同键任务。没有相应响应时保留待处理状态
& $python -m kg_pipeline research review $demo.directory --config .\configs\review.local.json
# 以下命令要求与所选来源一致的抽取配置
& $python -m kg_pipeline research recount $demo.directory --config .\configs\llm.local.json --round 1
& $python -m kg_pipeline research recount $demo.directory --config .\configs\llm.local.json --surface
& $python -m kg_pipeline research recount $demo.directory --config .\configs\llm.local.json --chapter chapter:ds:1
```

配置结构沿用 [模型调用说明](MODEL_CALLS.md)。上面的本地配置文件不随仓库提供。演示的构图配置见 [demo.py](../kg_pipeline/research/demo.py)，复核配置见 [cli.py](../kg_pipeline/research/cli.py)。

- X01 只从固定差集生成任务。按端点名称和别名搜索范围内的课件文字，优先两端共同命中，最多选 8 个命中页，各附同一文件相邻一页。只出现复合词时，嵌套短词不另计命中。零命中和覆盖不足分别给出 no_candidate_pages 和 insufficient_coverage，直接计证据不足。
- 可判定候选要求复核提供方与抽取方不同。旧版若缺少提供方，尝试从原任务账本读取，仍不明确则停止。每个对象三次独立请求，支持票必须能回指送审片段和原文。2 比 1 取多数，各一票计证据不足。缺票只记 pending 或 failed。全部完成分布和模型判断子集分开计算。复核后的跨章统计仅使用完成且当前课件文本未检出支持的候选，与原共同关系比较。
- 分章按片段所属章节选取原始轮次，另建 scope_id。跨章不可拆片段须重新准备和抽取。单轮对照把该轮门槛改为一次，表面名称对照取消语义别名归并。二者不同时改变。派生结果重新核验讲解和关系，缺票时不输出最终统计，不计作新增抽取轮次。
- Python 公开入口为 kg_pipeline.research.analyze、review 和 recount。后两者默认只回放，传入 send 时复用 Phase 3 的预算、重试和检查点。演示和自动化测试只注入本地模拟响应。正式研究需先核定模型、授权、预算和完整材料，本次未执行真实推理。

## 自验记录

2026-12-20，Windows、Python 3.13.3。运行 `.\scripts\check.ps1`，83 项测试通过，含 13 项新增回归。TypeScript、Vite、doctor、uv 离线锁检查通过。浏览器核对健康页版本、重新检查和 SVG。旧版 0.5.0 部分覆盖快照可融合，比较被阻止。合成完整样例、单票恢复和篡改拒绝按预期通过。

本阶段没有真实课程研究结论。跨章归属阈值、真实检索效果和复核模型质量仍需核定。网页学习与研究入口、正式发布和实际视频回放按后续计划验收。
