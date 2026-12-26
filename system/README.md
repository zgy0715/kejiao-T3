# 正式工程开发说明

以下命令均从仓库的 `system` 目录执行。脚本使用自己的路径定位工程，无需激活虚拟环境。

作者验收已有本机课程时，启动服务后打开[课程首页](http://127.0.0.1:5050/)，按[产品重修与作者验收](docs/PRODUCT_REDESIGN.md)确认的单项任务操作。合成演示使用[独立数据目录](docs/WEB.md#离线演示)。

现行工程为 v0.7.4。[教学内容设计](docs/TEACHING_CONTENT.md)说明如何从分源图走向可核查的知识点讲解和具体关系说明。[数据契约](docs/DATA_CONTRACTS.md)列明当前限制。设计中的生成与核验流程尚无运行命令。

| 命令 | 用途 |
|---|---|
| `.\scripts\setup.ps1` | 按 uv.lock、package-lock.json 安装依赖，初始化目录并执行完整检查 |
| `.\.venv\Scripts\python.exe -m kg_pipeline web-demo` | 在独立数据目录发布合成查找课，见[离线演示](docs/WEB.md#离线演示) |
| `.\.venv\Scripts\python.exe -m kg_pipeline publish 研究结果目录` | 校验来源、研究包和学习卡后切换试跑版本，可附加 --review 与 --media |
| `.\.venv\Scripts\python.exe -m kg_pipeline releases` | 只读列出当前发布 |
| `.\scripts\start.ps1` | 在本机启动 Flask，提供已构建页面与接口 |
| `.\scripts\check.ps1` | 运行 pytest、TypeScript 类型检查、Vite 构建与 doctor |
| `.\.venv\Scripts\python.exe -m kg_pipeline --help` | 查看可用子命令 |
| `.\.venv\Scripts\python.exe -m kg_pipeline init` | 仅补齐缺少的数据目录，保留原有内容 |
| `.\.venv\Scripts\python.exe -m kg_pipeline doctor` | 只读检查本地目录和构建入口，打印环境版本、路径与启动地址 |
| `.\.venv\Scripts\python.exe -m kg_pipeline validate schemas/examples/subtitles.json` | 离线验证跨条目原文、时间戳与引用 |
| `.\.venv\Scripts\python.exe -m kg_pipeline schema` | 向标准输出写入 JSON Schema |
| `.\.venv\Scripts\python.exe -m kg_pipeline prepare` | 根据本地计划生成资料清单、分段、原文位置和质量报告，详见[预处理说明](docs/PREPARATION.md) |
| `.\.venv\Scripts\python.exe -m kg_pipeline audit-chapter --course ds --chapter ch05` | 只读检查[章节候选、共享页和试跑范围](docs/CHAPTER_AUDIT.md)，需要对应的本地计划和原件 |
| `.\.venv\Scripts\python.exe -m kg_pipeline materials --course ds --chapter ch05` | 在本机[登记单章资料](docs/CHAPTER_AUDIT.md)，可另加 --media 指定原页清单。重新登记替换阅读索引 |
| `.\.venv\Scripts\python.exe -m kg_pipeline llm estimate` | 离线估算当前开发候选包的请求量和重试上界 |
| `.\.venv\Scripts\python.exe -m kg_pipeline llm demo` | 使用合成输入验证调用与回放，详见[模型调用说明](docs/MODEL_CALLS.md) |
| `.\.venv\Scripts\python.exe -m kg_pipeline graph estimate` | 按构图提示词和当前候选包离线估算，未提供额外工作量时只算抽取 |
| `.\.venv\Scripts\python.exe -m kg_pipeline graph demo` | 用合成课件和字幕构建两份试跑图谱，见[自验说明](docs/SOURCE_GRAPHS.md) |
| `.\.venv\Scripts\python.exe -m kg_pipeline graph verify 文件路径` | 只读检查分源快照记录、引用和内容摘要 |
| `.\.venv\Scripts\python.exe -m kg_pipeline research demo` | 执行合成双源构图、融合、统计、独立复核与导出，见[研究自验说明](docs/RESEARCH.md) |
| `.\.venv\Scripts\python.exe -m kg_pipeline research verify 结果目录` | 离线重算研究结果并比对 JSON、CSV 与 SVG |
| `.\.venv\Scripts\python.exe -m pytest -q` | 独立运行后端测试 |
| `npm.cmd --prefix webapp run build` | 重新检查类型并构建前端 |

`doctor` 返回 0 表示目录与构建入口齐全，1 表示缺项，2 表示配置或文件系统错误。它不探测运行中的端口，也不验证课程资料完整性。运行中访问 [健康检查](http://127.0.0.1:5050/api/health) 验证实际连接。数据校验的输入格式、错误与版本约定见[数据契约](docs/DATA_CONTRACTS.md)。

## 本地配置

默认配置可直接启动。若需修改，将 `.env.example` 复制为同目录下的 `.env.local`，已有配置请直接编辑。进程环境变量优先于本地文件，本地文件优先于默认值。

| 变量 | 默认值 | 说明 |
|---|---|---|
| KG_DATA_DIR | data | 数据根目录，相对路径从 system 解析。自定义路径宜放在仓库外，切换后重新执行 init |
| KG_PORT | 5050 | Flask 本地端口，1 至 65535，开发代理共用 |
| KG_LOG_LEVEL | INFO | DEBUG、INFO、WARNING、ERROR 或 CRITICAL |
| KG_LLM_API_KEY | 空 | 仅供显式在线执行，禁止写入版本库 |

开发时在两个 PowerShell 窗口分别执行 `.\scripts\start.ps1` 与 `npm.cmd --prefix webapp run dev`，访问 [Vite 页面](http://127.0.0.1:5173/)。配置改变后重启两个进程。前端只向同源的 `/api` 发起请求。

## 脚本以外的安装方法

在已安装 uv 和 Node.js 的环境中，依次执行以下命令。Windows 可用 `.\.venv\Scripts\python.exe` 替换下面的 `.venv/bin/python`。

```sh
uv sync --locked
npm --prefix webapp ci --ignore-scripts
.venv/bin/python -m kg_pipeline init
.venv/bin/python -m pytest -q
npm --prefix webapp run build
.venv/bin/python -m kg_pipeline doctor
.venv/bin/python app.py
```

## 常见情况

- 页面显示“后端未连接”时，检查 Flask 日志、端口及 Vite 代理。恢复后点击“重新检查”。
- 数据目录待初始化时，检查 KG_DATA_DIR 是否为预期位置，再运行 init。
- 返回 WEB_NOT_BUILT 时，检查构建命令是否成功。页面只读取本次构建的静态资源。
- 本地服务只监听回环地址，供课程开发与演示使用。正式部署方案在后续阶段验证。
