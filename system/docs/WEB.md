# 网页运行、发布与浏览器检查

工程 0.7.4，从 system 目录在 PowerShell 7 下操作。使用前执行一次 `./scripts/setup.ps1`。已安装旧版依赖时也要按更新后的锁文件重新安装。

本机显式登记后，导航栏显示[课程资料](http://127.0.0.1:5050/materials)。登记流程和回归方法见[章节核查](CHAPTER_AUDIT.md)。学习、研究分别优先读取当前学习版和实验版，缺少时优先回退到试跑，跨页面查看已选版本时保留其编号。选择器标明用途和历史版本。

## 启动本机已有课程与作者验收

在 system 目录执行 `./scripts/start.ps1`，打开[课程首页](http://127.0.0.1:5050/)。当前服务读取相同数据根目录下的已有发布。核对服务连接可访问[健康检查](http://127.0.0.1:5050/api/health)。

下表介绍现有页面，供作者认识当前功能。产品方向和逐项验收任务见[网页产品重修与作者验收](PRODUCT_REDESIGN.md)。

| 现有页面 | 当前提供的内容 |
| --- | --- |
| 首页（/） | 正式课程目录和知识地图入口，历史图谱、当前阅读与核查入口 |
| 知识地图（/course-map） | 正式课程按章聚合、核心知识点、跨章联系及资料状态 |
| 历史图谱（/archive） | MVP 历史课程的章节与网络浏览 |
| 学习（/learn） | 已登记的首讲重点图、完整图及分源查看、知识点和关系阅读、精确原文回查；原学习页可由 `/learn?layout=classic` 进入 |
| 课程资料（/materials） | 已登记的 PPT 页、课堂字幕、检索及讲段候选对应 |
| 研究（/insights） | 来源图指标、可比性和可用的研究数据 |
| 试跑核查（/pilots） | 原始请求、各轮结果、失败原因以及抽取阶段记录 |
| 问答（/ask） | 当前概念下的原文检索 |

真实使用的反馈和页面判定由作者确认。下文浏览器操作用于开发者检查现有功能。

Phase 7.6.4D 在 `/insights?course=ds` 按已登记的回顾性研究展示研究发现、分章统计、候选及原文和方法范围。`GET /api/studies` 读取本地已校验的研究目录，`GET /api/studies/<comparison_id>` 返回固定统计与关系列表，`/relations/<relation_id>` 返回所选来源原文和X01检索页。`/export` 支持指标CSV、候选CSV、关系CSV、研究JSON及图表SVG。文件摘要、三章投影和原来源发布ID在登记时验证。显式 `release_id` 仍可访问原分源试跑研究页面。

本地登记命令为 `python -m kg_pipeline research register-retrospective <本机登记JSON>`，登记经验证的研究导出、章投影、固定学习发布及可选的独立复核文件。真实文件及登记清单保留本机。网页查询及导出仅使用已登记数据，无新增模型调用。

## 图谱改版后的验收场景

当前 `/archive` 为历史课程图入口。[正式课程知识地图](http://127.0.0.1:5050/course-map?course=ds) 读取章节发布和局部诊断证据；从正式章进入[学习页](http://127.0.0.1:5050/learn) 默认打开已登记重点图，支持在同页读取现有已核验原文、切换完整图及来源。其他未登记阅读布局的发布沿用原学习页。下列场景对应[产品重修方向](PRODUCT_REDESIGN.md)和[教学内容设计](TEACHING_CONTENT.md)。

1. 桌面 1280×720 首次进入全课，检查实际覆盖、章节、核心点名和有依据的跨章联系。未覆盖时说明缺口。搜索未展开的点，进入章、讲和局部，再按原路返回。
2. 整讲首屏能辨认多个主题。选点看含义、条件和来源，选线看具体联系。核对焦点、缩放和位置保持，确认纯引用点、缺证和待核关系没有生成无依据的结论。
3. 从一句讲解打开对应原页或字幕，检查命中高亮、展开上下文、翻页与返回。切换来源后核对每条引文与当前快照一致。不能把切换前的选中内容误留在另一来源。
4. 在 390×844 下重复点选、查看证据和返回，检查标签遮挡、详情关闭和触控可达性。断开外网后仍能读取本机已发布内容。

记录发布版本、来源、视口和失败步骤。开发者浏览器回归与作者实际操作分栏记录，历史图冒烟检查不能代替新版验收。

2026-12-27：首讲真实发布上的场景 2–4 已完成桌面及窄屏的点选、阅读、原页/字幕命中、翻页、展开、返回、完整图及分源切换检查，配套 215 项后端测试、4 项前端测试和构建通过。本机本次使用已有数据，无模型请求。全课首屏与跨章导航、真实视频、独立断网演练及作者实际操作另行验收。

2026-12-29：7.6.3A 正式课程目录及查找章学习版接入完成，三条真实诊断桥梁支持课件页、字幕时间及精确原文高亮。开发者桌面与390×844窄屏验证首页到地图、诊断关系、正式知识点、返回关联选择、分源切换、别名搜索及另一课程的待构建状态。两份诊断原课件的本机下载接口经哈希校验返回200。242项后端测试、5项前端测试及构建通过。作者确认交付并批准提交，其他章节正式构建和全课研究比较待后续进行。

## 课程首页与试跑核查

在 system 目录用 PowerShell 执行。以下两个命令只读已存在的本机材料，分别写入独立索引，不联网。路径变量分别指向旧展示数据目录、已完成的试跑数据目录和试跑时的本机模型配置。未登记时不展示对应入口。

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m kg_pipeline archive $legacyData
& $python -m kg_pipeline pilots $pilotData --config $config --versions graph-1 graph-2 graph-3
```

1. 旧展示目录只需 courses.json 与 graphs 下对应的展示文件。打开[首页](http://127.0.0.1:5050/)，选择旧课进入[总览](http://127.0.0.1:5050/archive)。核对核心图最多 80 个点，切换完整图、章节、来源与关系类型。按别名选点，检查首批邻居及展开，缺失来源须提示。旧版计数按名称和有向三元组去重，不能作研究分母。
2. 打开[核查页](http://127.0.0.1:5050/pilots)，切换提示方案、片段和轮次。检查未采纳请求没有补入其他轮次的结果。页面只统计抽取阶段，判断、复核和其他任务的费用应另查同一账户的完整账本。
3. 打开[学习页](http://127.0.0.1:5050/learn)查看已发布的版本，点击连线或关系列表核对条件、原页与时间。试跑可在数据根 indexes/trial-notes.json 中用 releases 按发布 ID 登记多份疑点，每份将该版本的边 ID 映射到非空说明。旧的单份 release_id/notes 格式兼容。旧版带标注时首页保留历史入口，标注不改变模型票、发布文件和研究数据。
4. 到研究页检查同一版本。覆盖不完整时禁止显示正式差集。无视频时只展示字幕原时间。

完整网络节点过多时按实际连通分量布局，孤立节点集中，优先显示连接较多的知识点名称。缩放、切换分支图、搜索与目录均可浏览原有节点及联系。布局只改变前端坐标。可在 webapp 下通过 `node --test tests/network-layout.test.mjs` 检查分组和顺序稳定性。

## 离线演示

在独立 PowerShell 窗口使用临时合成数据目录和端口 5051。后续本节的发布和预览命令都使用这个窗口中的环境。

```powershell
$python = '.\.venv\Scripts\python.exe'
$env:KG_DATA_DIR = Join-Path ([System.IO.Path]::GetTempPath()) 'kejiao-t3-web-demo'
$env:KG_PORT = '5051'
$env:KG_QA_CONFIG = $null
& $python -m kg_pipeline init
& $python -m kg_pipeline web-demo
& $python -m kg_pipeline releases
.\scripts\start.ps1
```

打开[合成学习页](http://127.0.0.1:5051/learn)，选择查找样例，再选二分查找。课件给出定义，字幕用三个数演示查找。[合成研究页](http://127.0.0.1:5051/insights) 应显示 3 条共同、1 条仅课件和 2 条字幕候选。点击候选可查看原句和时间。这组数据的复核状态为待复核。环境查询在[健康页](http://127.0.0.1:5051/health)。按 Ctrl+C 停止服务。

web-demo 使用自行编写的合成句子和固定响应，在 raw 下生成 PPTX 和 SRT，经双源三轮、融合、重算校验和发布。只切换 ds 的 trial 指针。重复运行相同输入复用账本。测试和演示不读取真实课件或在线凭据。

## 接入原页

PowerPoint 可用时，在数据根目录 raw 下放置与登记路径、哈希一致的本地 PPTX，按原始页码导出 PNG。下面在合成演示窗口中使用刚生成的课件。多版本时选择与本次课件内容哈希前 16 位匹配的文件。

```powershell
$data = (Resolve-Path -LiteralPath $env:KG_DATA_DIR).Path
$deck = Get-ChildItem "$data\raw\search-demo\*.pptx" | Sort-Object LastWriteTime -Descending | Select-Object -First 1
$media = .\scripts\render-slides.ps1 -Deck $deck.FullName -AssetId asset:ds:deck -Pages 1 -DataDir $data
& $python -m kg_pipeline web-demo --media $media
```

脚本只读打开受信任的本机演示文稿。原图按源文件摘要和页码放入 raw/previews，输出的 JSON 清单仅留本机。再次发布不会覆盖旧版本。转换失败可省略媒体清单，页面保留摘录、页号与可用的原课件入口。降级不算原页通过。

## 发布其他研究结果

以下继续使用合成演示的数据根目录。

```powershell
$demo = (& $python -m kg_pipeline research demo | ConvertFrom-Json)
& $python -m kg_pipeline publish $demo.directory --review $demo.review
& $python -m kg_pipeline releases
```

该演示使用甲、乙等符号，包含 5 条关系和 2 条经模拟复核的候选。复核结果的默认文件名带内容摘要，须使用对应比较导出的原文件。省略 --review 保留原始差集。发布先调用 research verify，校验来源记录、卡片和引用，再保存只读内容包。最后按课程和用途原子替换当前指针。校验失败时原指针保持不变。可在课程选择框读取旧版本，重新发布相同输入及同一组附件可恢复对应内容。历史包和运行账本不可手工编辑。

学习和实验须从[冻结范围](SOURCE_GRAPHS.md)重新构建。发布校验拒绝缺少计划来源的结果。网页资料浏览只读取已有发布。联网问答按本机配置、允许的发布版本和显式请求开启。

## 接口和数据范围

- GET /api/meta 读取当前课程。history=1 包含历史发布。release_id 固定单一版本。图谱请求携带 course、release_id、view、snapshot_id。source=mixed 兼容 merged，参数冲突返回 400，缺项 404，版本不兼容 409。无已发布版本时首页给出指引。
- GET /api/graph、/api/node、/api/concepts/{id}、/api/concepts/{id}/relations、/api/search 共用版本选择。章节、关系类型和来源状态分别使用 chapter、relation_type、source_state。概念邻域按不同邻居截取，默认 8 个。先修、应用、对比优先进入重点联系，共最多 3 条，排除潜在冲突。列表按 limit 和 next_cursor 继续查询，改变条件须重置游标。讲解卡仅展示同来源已核验原句。当前不自动改写事实或生成程序示例。
- GET /api/relations/{id}/evidence 仅返回该边的依据，独立复核另列。GET /api/media/{id} 只接受当前包登记的文件，按摘要核对，视频支持 Range。下载不开放路径参数。
- GET /api/lecture-map、/api/lecture-reading 共用已发布快照及来源的选择，读取本机登记的讲次布局与当前知识点或关系的原文。精确命中区间和相邻页号由原发布及其媒体索引提供。布局登记、证据身份检查和待复核关系的显示规则见 [首讲界面设计](LECTURE_MAP.md)。
- Phase 7.5.5 的讲解读取以 `teaching_id` 和原图发布绑定。`lecture-reading` 返回 `teaching.facts`、来源、条件以及各自 `citations` 指向当前读取数组的 `proof_index`。每条引用可切换到实际原文子区间；字幕原句及近邻通过 `highlight_spans` 的准确字符位置显示。未生成或未通过的对象回退到原文。版本下拉显示已登记的讲次或章节标题，局部诊断页面保留各自发布范围。Phase 7.5.6 新增 `layout.scope_level`（`lecture`/`chapter`，默认 `lecture`）及本机讲解复核索引；`teaching.review_count` 提示当前对象被暂缓呈现的已核验事实数量，仍可读取对应原文。章级重点、完整图、原文与来源切换共用同一发布 ID。
- POST /api/question 传入相同版本参数、concept_id、question 和可选 history。服务端最多使用最近 3 轮、6 条引用和 4500 个引文字符。默认文本排序，有本地 similarity 实现时两路各取前 10，按倒数排名融合。create_app 可注入 answer 与 validate 进行独立测试。越界或核验不通过，整次生成文字清空。在线问答已有本机 `KG_QA_CONFIG` 配置入口。真实问答的发送范围、费用与质量需单独确认和验证。
- GET /api/insights、/api/metrics、/api/comparisons、/api/comparisons/{id}、/api/snapshots/{id}、/api/runs、/api/runs/{id} 返回冻结指标、版本和运行信息。GET /api/export 的 format 为 csv、candidates、json 或 svg，使用选中版本的完整范围。页面下钻仅过滤关系清单，不改变主表和导出分母。
- 浏览器只在本机保存 kg.learn.v2.课程ID。以概念 ID 读取，已确认合并可按重定向查询。可在同源读取旧键，或在旧站点开发者工具运行 [导出脚本](../scripts/export-legacy.js)，按原课程 ID 导出。脚本支持 kg.note.课程.名称 和 kg.progress.v1 中按课程、名称嵌套的数值状态。先保留原始 JSON，再在新页“迁移学习记录”中预览。无法唯一匹配的行手动认领，冲突版本保留于各知识点下。重复导入会去重，当前页面可在下一次编辑前撤销。刷新后未认领条目可从原文件再次载入。浏览器清除站点数据会删除本地笔记。

## 视频接入和限制

自 0.7.1 起，视频的 lecture 必须等于新字幕快照为该 asset_id 保存的讲次。旧结果没有讲次映射时，可继续读取原发布。需要新挂视频时，使用包含正确 LectureMap 的原输入回放构图，再重建研究包及其附件。不能通过手改快照或仅匹配课程编号补挂。

--media 接受 JSON 数组，可合并预览记录和视频记录。视频示例中的摘要需换成已登记字幕及实际 MP4 文件的 SHA-256，path 相对 raw。时间单位均为毫秒。checks 的每一对数字依次表示字幕时间和实测视频时间。

```json
[{
  "asset_id":"asset:ds:sub", "source_hash":"替换为字幕文件摘要",
  "lecture":"lecture:ds:1", "path":"lesson.mp4", "sha256":"替换为视频文件摘要",
  "duration_ms":9000,
  "segments":[{"start_ms":500,"end_ms":2000,"offset_ms":3000,"verified":true,
               "checks":[[600,3600],[1200,4200],[1900,4900]]}]
}]
```

仅对已人工核对讲次、字幕文件和视频的记录设置 verified。每段开头、中间、末尾均须有检查点，偏移后误差不超过 2 秒。引用绑定字幕条目，完整落在唯一可用区间时才提供回放。目标时间取条目起点加偏移，播放提前 2 秒且不早于视频起点。无唯一匹配时保留原句及字幕时间。当前工具不自动鉴定讲次，也没有测过真实视频的跳转误差。

## 2026-12-20 自验

Windows、Python 3.13.3、本地 Flask、React 18、内置浏览器。运行 `./scripts/check.ps1`，原 83 项加新增 18 项，共 101 项通过。TypeScript、Vite、doctor、uv 离线锁检查通过。针对新增接口可运行 `./.venv/Scripts/python.exe -m pytest -q tests/test_web_release.py`。

| 检查 | 合成结果 |
|---|---|
| FR05、FR10 | 损坏表格拒绝发布，旧版本保持可读。单源不标差集。26 条联系默认取 8 个邻居，字幕切换后从 5 条中重选 3 条，展开可达全部 |
| FR06 | PowerPoint 只读渲染查找样例第 1 页，浏览器加载 1440×810 PNG。合成字节流验证 Range 206、越界访问拒绝、校准超差停用，未验证真实视频解码 |
| FR07、FR09 | 双源演示的 2 条候选可下钻至原句。独立复核挂在正确比较上，CSV、JSON、SVG 均带版本标识 |
| FR08 | 离线问题可返回原句。模拟正确事实、错误引用、核验失败、超时与单源排序，失效时无残留生成文字 |
| FR12、FR14 | 1280×720 可见定义、示例、出处、重点联系。双图同步选中，缺失端明确说明。390×844 打开和关闭详情。笔记与状态刷新保留，清空撤销、导入预览、待认领、重复导入和撤销已操作 |
| 开发性能 | 6 点 6 边查找样例，Flask 测试客户端各预热 1 次再取 100 次，邻域、详情、第一条边证据 p95 分别为 1.83、1.80、1.74 毫秒。未计网络和浏览器渲染 |

真实两门课覆盖、全部图像页、逐讲视频、联网问答和大图性能均待验。先修路径 X02 按开发计划后续启用。以上结果只用于开发检查。
