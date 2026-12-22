# 工程结构

## 已实现

- `portal.archive` 从显式指定的旧课程展示文件创建本机只读索引。版本摘要固定查询对象，按名称和有向关系键去重。旧图不写入构图任务、Release、问答证据或统计分母。
- `graph.pilot` 从同一试跑范围回放各批原始请求，按任务身份校验后生成独立核查索引。网页只读。试跑疑点绑定 release_id 与关系 ID，在展示层提示，不改模型票、关系集合或 X01 结论。
- 编号版任务对渲染后的实际正文取摘要，以原文偏移还原证据。语义判断只使用单个请求内的短编号，入库前恢复完整证据 ID。关系提示词修订生成独立任务，其他阶段沿用原有身份。

- `preparation.frozen` 复用章节核查的完整性检查，按人工核对的讲段构造单章学习或实验输入。范围摘要绑定用途、覆盖、原件、教学段、分块和依据。任务另绑定模型配置及提示词。graph verify 对照冻结计划复算本来源输入，publish 校验发布来源是否齐全。
- `portal.materials` 仅在命令行显式登记后生成一份本机阅读索引。资料和图谱分别读取，阅读索引不生成教学事实、问答证据或研究分母。HTTP 不接受本机文件路径。

- `preparation.audit` 通过 [audit-chapter](CHAPTER_AUDIT.md) 提供只读章节核查。按 prepare 的计划、文件集合和内容摘要复算版本，检查处理文件后按教学段和资料 ID 关联字幕、页码、异常与试跑标记。调用 graph 的实际抽取计划离线估算，未接入发送器或发布指针。
- 新建字幕快照的 audit.subtitle_lectures 保存范围内字幕资料到讲次的唯一映射。portal.media 按该映射、字幕哈希和视频哈希检查视频归属。旧快照仍可读取，缺少映射时不允许新挂视频。研究包沿用 research-1 并核对旧版本摘要。

- `kg_pipeline/research` 读取一份或两份最终快照。fusion 核对输入、解析已确认的重定向、合并节点和规范关系并保存来源。metrics 从分源记录和三轮提及重算，sampling 生成开发抽检清单。review 独立检索课件，估价和执行共用检索及请求计划。recount 复用抽取响应并对派生范围重新计票和送审。export 在临时目录内校验整组结果后写入本地。详见[研究分析](RESEARCH.md)。

```text
最终分源快照 → 校验、身份与条件分组 → 融合图及分源证据
             → 可比性检查 → Comparison 和原始差集 → X01 独立复核
原始三轮提及 → 按章、轮次或表面名称重算 → 独立核验 → 诊断结果
```

- `kg_pipeline/graph` 提供 `extraction_plan`、`Lexicon` 和 `build`。extraction 在采纳响应前校验结构和原文位置，names 生成同源候选并处理冲突，judgments 用独立请求核验同义、讲解与关系，source 按冻结身份和来源轮次计票，snapshot 生成契约记录、诊断和摘要。cli 校验临时文件后整体写入[分源快照](SOURCE_GRAPHS.md)。

从准备结果到快照的数据流如下。

```text
trial.json 或已核对的单章范围 + offsets.jsonl
  → 同模板、同参数、分来源各三轮抽取 → 原始提及与证据
  → 各源独立生成同义候选 → 三次判断 → 映射冻结
  → 各源分开统计讲解、端点及关系的轮次
  → 按概念与关系条件组各核验三次 → K、R 和最终边
  → snapshots/<用途>/<摘要>/{ppt,sub}.json（仅写入已选来源）
```

两份映射共用版本号，版本号绑定两个来源的映射摘要及本地词表摘要。候选检索、送审原文和内容判定均限定在单源内。融合检查重定向冲突，禁止跨来源累计票数。研究结果固定来源快照 ID、程序版本和指标规则，复核及诊断不回写分源图或差集。

- `kg_pipeline/llm` 将本地试跑范围转换为独立请求。plan 生成稳定身份与估算，engine 控制预约费用、调用和结果采纳，storage 管理本地互斥锁与原子检查点，transport 处理 HTTPS 请求。模拟调用、在线执行和只读回放分开，见[调用说明](MODEL_CALLS.md)。

- `kg_pipeline/preparation` 读取本地计划，按课程登记资料、核对哈希、解析文件、建立教学段与页段候选映射。分段模块只接收同源同段的输入，输出 Chunk、位置索引和修订日志。写入按输入版本隔离的目录，校验通过后更新独立的 prepared.json，供后续试跑读取。

- `kg_pipeline/contracts` 定义持久化记录和跨记录约束。离线命令和测试使用同一校验入口。Pydantic 生成的 [JSON Schema](../schemas/records.schema.json) 随代码提交，测试检查生成结果与已提交文件是否一致。字段间和记录间的约束由 Python 继续校验，见[数据契约](DATA_CONTRACTS.md)。

- `kg_pipeline/config.py` 从本工程读取版本与本地配置，校验端口、路径和日志级别。日志输出到控制台。
- `kg_pipeline/workspace.py` 负责受控数据目录的创建与缺项检测。只有显式初始化会创建目录。
- `kg_pipeline/__main__.py` 提供 init、doctor、validate、schema、prepare、llm、graph、research、web-demo、publish、releases、版本与命令帮助。命令行与 HTTP 共用目录检查逻辑。
- `app.py` 通过 create_app 创建 Flask 应用。挂载 portal 蓝图，同源提供学习、研究、问答、健康检查页和 assets 资源。未注册的接口与不支持的方法返回带 code、error 的 JSON。
- `webapp/src` 使用 React 18 和 TypeScript。Portal 先发现版本，Learn 以 ECharts 展示关系，React Flow 提供章节导航。Sources 展示原文、媒体与问答，Notes 只写浏览器本地存储。Research 读取冻结指标与候选。每次查询按 URL 关联结果，切换对象中止旧请求。
- `kg_pipeline/portal` 的 release 重算校验研究包并绑定可选复核，cards 生成经校验的引用卡、排序依据与坐标。http 校验课程和视图，query 统一筛选、排序与分页，media 限制文件范围及校时，question 控制检索和整次回退，insights 从同一版本投影研究结果。详见[发布与自验](WEB.md)。

## 请求与文件访问

开发环境由 Vite 将 /api 转发至 Flask。构建后由 Flask 同源提供首页和静态资源。GET /api/health 返回如下结果。

```json
{"status":"ok","version":"0.7.3","data_ready":true}
```

status 表示接口可响应，data_ready 只表示目录存在，响应不包含机器路径或凭据。网页请求不会创建目录、运行抽取或调用模型。旧版 /api/build 未注册。

## 数据目录与后续实现

init 在配置的数据根目录下创建 manifests、raw、processed、runs、mappings、snapshots、indexes、releases 和 previews。各目录分别存放清单、受控原件、处理片段、任务记录、映射、快照、索引、发布清单和预览。当前目录为空也可启动。

HTTP 查询按课程、用途和发布版本读取。试跑和学习分别按课程维护指针，实验按课程与范围维护指针。常用布局和统计在发布前生成，历史布局或自定义邻居数缺少坐标时按相同规则补算。浏览器不启动批任务。
