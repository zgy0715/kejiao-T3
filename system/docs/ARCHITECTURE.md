# 工程结构

## 已实现

- `kg_pipeline/research` 读取一份或两份最终试跑快照。fusion 核对输入、解析已确认的重定向、合并节点和规范关系并保存来源。metrics 从分源记录和三轮提及重算，sampling 生成开发抽检清单。review 单独检索 PPT 并复核，recount 复用抽取响应并对派生范围重新计票和送审。export 在临时目录内校验整组结果后写入本地。详见[研究分析](RESEARCH.md)。

```text
最终分源快照 → 校验、身份与条件分组 → 融合图及分源证据
             → 可比性检查 → Comparison 和原始差集 → X01 独立复核
原始三轮提及 → 按章、轮次或表面名称重算 → 独立核验 → 诊断结果
```

- `kg_pipeline/graph` 提供 `extraction_plan`、`Lexicon` 和 `build`。只接收试跑范围。extraction 在采纳响应前校验结构和原文位置，names 生成同源候选并处理冲突，judgments 用独立请求核验同义、讲解与关系，source 按冻结身份和来源轮次计票，snapshot 生成契约记录、诊断和摘要。cli 校验临时文件后整体写入两个分源文件，详见[分源构图](SOURCE_GRAPHS.md)。

从准备结果到快照的数据流如下。

```text
trial.json + offsets.jsonl
  → 同模板、同参数、分来源各三轮抽取 → 原始提及与证据
  → 各源独立生成同义候选 → 三次判断 → 映射冻结
  → 各源分开统计讲解、端点及关系的轮次
  → 按概念与关系条件组各核验三次 → K、R 和最终边
  → snapshots/trial/<摘要>/{ppt,sub}.json
```

两份映射共用版本号，版本号绑定两个来源的映射摘要及本地词表摘要。候选检索、送审原文和内容判定均限定在单源内。融合检查重定向冲突，禁止跨来源累计票数。研究结果固定来源快照 ID、程序版本和指标规则，复核及诊断不回写分源图或差集。

- `kg_pipeline/llm` 将本地试跑范围转换为独立请求。plan 生成稳定身份与估算，engine 控制预约费用、调用和结果采纳，storage 管理本地互斥锁与原子检查点，transport 处理 HTTPS 请求。模拟调用、在线执行和只读回放分开，见[调用说明](MODEL_CALLS.md)。

- `kg_pipeline/preparation` 读取本地计划，按课程登记资料、核对哈希、解析文件、建立教学段与页段候选映射。分段模块只接收同源同段的输入，输出 Chunk、位置索引和修订日志。写入按输入版本隔离的目录，校验通过后更新独立的 prepared.json，供后续试跑读取。

- `kg_pipeline/contracts` 定义持久化记录和跨记录约束。离线命令和测试使用同一校验入口。Pydantic 生成的 [JSON Schema](../schemas/records.schema.json) 随代码提交，测试检查生成结果与已提交文件是否一致。字段间和记录间的约束由 Python 继续校验，见[数据契约](DATA_CONTRACTS.md)。

- `kg_pipeline/config.py` 从本工程读取版本与本地配置，校验端口、路径和日志级别。日志输出到控制台。
- `kg_pipeline/workspace.py` 负责受控数据目录的创建与缺项检测。只有显式初始化会创建目录。
- `kg_pipeline/__main__.py` 提供 init、doctor、validate、schema、prepare、llm、graph、research、版本与命令帮助。命令行与 HTTP 共用目录检查逻辑。
- `app.py` 通过 create_app 创建 Flask 应用。只提供健康检查、构建后的首页和 assets 资源。未注册的接口与不支持的方法返回带 code、error 的 JSON。
- `webapp/src` 使用 React 18 和 TypeScript。浏览器读取健康状态，显示连接失败、目录缺项或就绪，并支持重试。图形为装饰性示意，页面不加载课程数据。

## 请求与文件访问

开发环境由 Vite 将 /api 转发至 Flask。构建后由 Flask 同源提供首页和静态资源。GET /api/health 返回如下结果。

```json
{"status":"ok","version":"0.6.0","data_ready":true}
```

status 表示接口可响应，data_ready 只表示目录存在，响应不包含机器路径或凭据。网页请求不会创建目录、运行抽取或调用模型。旧版 /api/build 未注册。

## 数据目录与后续实现

init 在配置的数据根目录下创建 manifests、raw、processed、runs、mappings、snapshots、indexes、releases 和 previews。各目录分别存放清单、受控原件、处理片段、任务记录、映射、快照、索引、发布清单和预览。当前目录为空也可启动。

分源构图仅生成 trial 快照。后续 HTTP 查询按课程、用途和发布版本读取。模型调用、布局、统计和发布在网页请求之外执行。
