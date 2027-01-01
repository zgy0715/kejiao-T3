# Phase 3 模型调用与任务恢复

0.5.0 保留本文的简化候选演示。正式分源提示词、逐对象判断、证据定位与图谱输出由 [graph 命令](SOURCE_GRAPHS.md)负责。两套提示词使用不同任务键。graph 各阶段沿用下述账户、费用、取消与回放机制。

graph-6 的离线估价可附 `--structured-report` 及原件 `--root`，输入冻结后每片段仍生成三个独立请求。冻结结构化内容的摘要参与任务身份与快照审计；同一关系的具体限定条件达到两轮才进入三次独立核验，语义请求数随抽取结果确定。详见[结构化抽取接入](STRUCTURED_EXTRACTION.md)。

graph-6.2 沿用此调用接口，输入冻结后选择规则 `independent-evidence-1` 与提示、配置及输入摘要共同绑定任务身份。名称锚点、主讲解与补充依据分别核验，每片段仍独立抽取三轮。旧任务可用原配置复验。[独立取证](INDEPENDENT_EVIDENCE.md)记录相应的离线验收。

graph-6.3 使用 [后端收尾规则](EXTRACTION_COMPLETION.md)，基础请求数为片段数乘六，`estimate` 的 `lanes` 分别报告讲解与独立关系任务的输入字节、请求及最坏估价。每轮含两类独立提示和请求摘要，任务完成、重试、费用及续跑均使用原账户控制及独立请求键，新增调用范围仍须另行批准。

以下保留 0.4.0 引入的调用示例，现行工程为 0.7.4。命令从 system 目录执行。运行本地示例不需要联网、密钥或课程材料。命令行在标准输出返回 JSON，进度写入标准错误流。退出码 0 表示命令成功，1 表示任务暂停、取消或未完成，2 表示配置、文件或输入错误。

## 五分钟离线自验

```powershell
$python = '.\.venv\Scripts\python.exe'
& $python -m kg_pipeline llm estimate --bundle .\configs\llm.demo.json
& $python -m kg_pipeline llm demo --limit 2
$demo = (& $python -m kg_pipeline llm demo | ConvertFrom-Json)
& $python -m kg_pipeline llm status $demo.job_id
& $python -m kg_pipeline llm replay $demo.job_id
```

首次运行使用[合成片段](../configs/llm.demo.json)。每个来源各 1 块，独立三轮，共 6 个请求。限额命令执行 2 个请求后返回 1，正常暂停。第二次继续执行剩余 4 个，结果应为 accepted=6、attempts=6、replayed=6。再次执行时已完成结果保持不变。演示账户 demo 的用量、单价和余额全是虚构的测试数值，不代表真实账单。

要查看已采纳响应，在 replay 后加 `--show`。要按 Phase 1 契约核对运行凭据，执行以下命令。真实运行的响应可能含原文，请留在本地受控目录。

```powershell
& $python -m kg_pipeline llm records $demo.job_id | Set-Content -Encoding utf8 .\data\demo-records.json
& $python -m kg_pipeline validate .\data\demo-records.json
& $python -m pytest -q -k llm
```

## 估算开发候选包

```powershell
& $python -m kg_pipeline llm estimate --config .\configs\llm.example.json
```

默认读取本地 prepare 的当前指针，核对校验清单摘要与 trial.json 文件哈希。显式传入 --bundle 时直接验证指定文件。两种方式都要求一个 trial 范围、同课程同版本的两类来源、无重复 ID 和匹配的页段或字幕区间。estimate 不写任务状态，不读取 API 密钥，不向模型发送内容。

按 ppt 和 sub 分列。requests 为基础请求数，每个片段计三次。max_attempts 计入所有允许的重试。max_output_tokens、max_input_tokens 和 max_cost_cny 均按最坏情况计算。input_utf8_bytes 是三轮消息编码后的字节数，不是供应商分词结果。缺少价格或可靠输入上限时费用为 null，不能按免费处理。

可选 `--workload 文件.json` 估算后续工作量。示例如下。

```json
{"synonym": 2, "explanation": 1, "relation": 2, "fact": 3, "x01": 1, "card_generation": 1}
```

同义、讲解、关系、事实、X01 填待独立判断对象数，各乘三。card_generation、answer_generation 和 answer_validation 填实际计划请求次数。合计见 total_requests、total_max_attempts、total_max_output_tokens 和 total_max_cost_cny。金额假定各阶段采用当前配置的费率与上限，不同提供方需分开核算。没有填写的额外阶段不计入合计。这里只估算后续任务，不执行图谱构建或复核。

## 教学内容增量估价

[教学讲解方案](TEACHING_CONTENT.md)将原图讲解资格、撰写和事实核验分开。Phase 7.5.5 提供 `teaching-content targets/estimate/run/replay/verify`，按发布对象规划生成任务及最多五条事实的三次独立判断；生成后按实际送审数量执行，使用同一账户的预算控制及复用回执。

- `explanation` 统计分源图中概念是否有独立讲解的判断对象，不能代替对新写句子的核验。
- `card_generation` 填实际计划的生成请求次数。若整理事实也需推理，分列其次数并计入对应请求总量。复用合格原文、确定性排版与本地执行演示无需生成请求。
- `fact` 填需要重新核验的独立事实数，估算器按每条三次判断计算。一个对象可能产生多条事实。生成次数与事实条数分别估计。
- `additional_requests` 列出附加工作量，`total_requests` 还包含基础片段任务。仅估算教学增量时剔除已完成且可复用的基础任务，按阶段单列正常请求、重试上限、令牌与费用。尚不清楚事实条数时先给区间和停止条件。

核对实际用量、待核费用与可用额度后，将发送给模型的文字范围、脱敏方式、预计费用和最高限额交作者确认。新增讲次、付费方案变更、真实问答与 X01 分别授权。页面阅读和离线重放不触发新请求。

Phase 7.5.6 初始批准的首讲批次调整为查找全章三讲，采用作者提供的千问 AI 平台北京接口上的同版本 DeepSeek-V4.1-Flash-1214。全章计划独立 870 个抽取请求，续接归名/独立语义核验及合格教学事实的生成与独立三次判断。累计毛费用上限经作者批准提高至 12.50 元，按高峰未命中费率保守估价，免费额度及券抵扣以实际账单核对，余额不足暂停并提示。先前首讲单项接口验证费用计入本轮。旧诊断票据仅供对照、旧讲解版本保留可离线复验。全章 870 项抽取、1,503 项构图语义判断、93 项生成及 621 项事实判断已完成。累计毛费用估价 7.370292 元，传输异常待核预留 1.769472 元，总计 9.139764 元，余 3.360236 元；实际抵扣待账单核对。估价接口兼容按数据版本与按发布 ID 规划的正式任务身份。

Phase 7.6.4C 按作者确认的 X01 资格与正式复核分设独立预算账户，调用沿用冻结请求摘要、最多两次重试、原始回复和费用预留。智谱接口返回 429/1113 余额不足时停止发送及退避重试，保存错误详情和原请求待核预留。普通限流仍采用有界重试。确认资格合格、比较及计划一致后才可进入正式任务。

## 真实调用的准备条件

1. 复制 [llm.example.json](../configs/llm.example.json) 到 `configs/llm.local.json`。本地配置与 `system/.env.local` 被 Git 忽略。千问北京接口使用 `KG_HISTORICAL_LLM_API_KEY`、智谱官方接口使用 `KG_GLM_API_KEY`、DeepSeek 官方直连使用 `KG_DEEPSEEK_API_KEY`。对应已识别的 HTTPS 接口优先选择独立变量，旧通用 `KG_LLM_API_KEY` 保留兼容用途。每个变量的进程值优先于本地文件，显式指定的独立复核凭据仍使用其自身变量。不要在配置、命令参数、URL 或提示词中写入密钥。
2. 核实提供方授权、版本、JSON 输出兼容性、价格、参数与输入限制，并核查发送范围和个人信息。需要支持 messages 形式的 HTTPS 聊天接口，返回 choices、finish_reason、message.content 和 usage.prompt_tokens、usage.completion_tokens。endpoint 填完整 POST 地址，不支持重定向、凭据和查询字符串。provider、model 和 model_revision 记录提供方、模型和已知修订号，无法确定修订号时保留 null。首讲已有真实调用记录，新增任务仍须核对实际配置和授权。
3. input_token_cap 填供应商可保证的单次计费输入上限，须覆盖消息模板和服务端开销。另以序列化消息字节数检查明显过小的配置。字节检查不保证真实分词上限。input_cny_per_million 和 output_cny_per_million 分别填写每百万输入、输出 token 的保守人民币单价，budget_cny 是本地账户的累计预算。金额使用非负十进制字符串。非线性费率或存在未覆盖费用时不要启动。建议同时设置供应商侧硬限额。
4. 默认 temperature 为 0.2、max_tokens 为 4096、单次网络超时为 120 秒、自动重试上限 2。thinking 为 omit 表示不发送该字段，只有提供方明确支持时才设置 disabled。`provider: aliyun` 使用百炼 `enable_thinking: false`，DeepSeek 直连使用 `thinking: {"type":"disabled"}`；请求参数参与任务摘要。一个预算账户串行执行，同一时刻最多一个在途请求。
5. 先用本地配置估算。只有需要实际向提供方发送文本并接受可能的费用时，才运行带 `--online` 的命令。先用 `--limit 1` 检查一个逻辑请求，单个请求仍可能执行重试。

```powershell
& $python -m kg_pipeline llm estimate --config .\configs\llm.local.json
# 下行会向外部提供方发送一个片段
& $python -m kg_pipeline llm run --config .\configs\llm.local.json --online --limit 1
```

省略 --limit 会继续执行未完成的计划。生产用账号勿与合成测试混用。默认提示词仅验证候选知识点和原文引用格式，要求返回 JSON 对象，items 为数组，每项仅有 name 与 quote，quote 必须出现在当前输入片段中。命令只发送统一系统提示词和当前一个来源的文字。空数组会单列统计。结构通过不证明教学语义成立，也不能发布图谱。

## 预算与恢复

- account 指定累计预算账户，多个模型和配置共享该目录下的费用。更换账户或数据目录会开启独立记账。保留历史目录，不要通过删除旧任务释放额度。调整预算金额不改变请求身份。

- Phase 7.6.2 同一账户统一累计首次诊断、修订后诊断、达标后的正式查找全章构图及教学事实生成和核验费用。诊断门槛和正式首试结构门槛分别检查，诊断未达到预登记关系、归名及跨章联系要求时暂停全章付费运行。详见[正式构图](FORMAL_GRAPH.md)。

- Phase 7.6.4B1 支持显式免费配置。只有输入与输出单价均明确为0、预算明确为0且输入输出上限合法时，0元任务才可执行。缺失单价或上限、正价配0预算等情况继续阻止发送。免费任务同样需要真实用量和独立凭据，服务侧价格及权限另行核实。

- HTTP 429 按有限自动重试内有界退避，记录供应商错误码与精简详情。`--request-id` 的单项追加尝试仍保留于原账本。真实试跑须符合预登记的总尝试上限，超限恢复的开发诊断单独披露。免费 GLM 试跑尽管完成全部请求，模型资格仍因质量和稳定性不足暂停。

- 状态的 `input_tokens` 与 `output_tokens` 汇总整个任务实际尝试，包括没有单一来源归属的课程级同义判断。`sources` 的 ppt、sub 小计保持各自来源口径；历史状态直接从原尝试回算任务总量，不重写原始账本。
- 每次尝试先持久化输入和输出费用上界，再发起调用。收到可核验用量后按实际量与配置价格计费，失败重试也计算费用。超时或异常退出留下的未知用量按整次上界占用。用量缺失或超出申报上限会阻断原任务，需先核实账单和配置。
- 输入或输出上限、提供方、修订号、提示词、配置、实验组、片段内容及范围影响任务身份。独立轮次各有请求 ID，重试只新增尝试。相同请求只采纳一次。中断恢复跳过已采纳结果，校验缓存摘要，不跨配置借用。
- 任务保存在 `data/runs/账户/任务摘要/`。state.json 记录版本、提示词、参数、运行、请求、尝试、用量和响应摘要。`a<序号>.json` 为已采纳的结构化响应。回放只读本地已采纳结果。记录仅在本机保留，网页不负责运行任务。
- 用 Ctrl+C 中断，或在另一终端执行 `llm cancel 任务ID`。外部取消在下一次发送前生效，在途请求仍可能计费。重新执行原命令恢复。status 的 failures 列出失败的请求 ID。自动重试耗尽后，原命令跳过该项，带 `--request-id 请求ID` 可单独追加一次尝试，不覆盖已采纳结果。
- first_pass_ratio 使用已尝试请求数作分母，失败、格式错误和超时计入；empty_results 记录已采纳的空响应。状态 complete 只表示本批次全部请求完成。候选模型比较还需检查完整三轮、首次结构通过率、原句定位、费用和抽检结果。
- graph-5 原始失败回复可以经[离线重新验收](SOURCE_GRAPHS.md#graph-5-候选校验与离线重新验收)采纳。`revalidated` 单列这类请求数。原 Attempt 的 error、响应文件、用量与费用保留，原首试采纳数不随复验回填。回放核对原文件摘要与 Request 中的复验凭据。
