# 课程知识图谱系统

基于大模型知识抽取的课程知识图谱系统设计与实现 · 选题三

**Phase 7 · v0.7.4 开发中 · 作者验收与需求重审**

系统用课程 PPT 和课堂字幕构建知识图谱，帮助学生理解知识之间的联系、回查原文，并支持教师比较两类资料的知识结构。真实首讲已完成本机试跑，当前重点是图谱可读性、图上学习和后端跨讲次质量验证。公开演示使用合成资料。

- [产品重修方向与作者验收](system/docs/PRODUCT_REDESIGN.md)用于了解实际使用的问题、准备审阅及验收。
- [教学事实、知识点讲解与关系说明](system/docs/TEACHING_CONTENT.md)记录全课程设计、证据要求和验收口径。当前学习卡展示核验过的原文摘录，自动改写与逐条复核待实现。
- [开发阶段与完成条件](system/docs/DEVELOPMENT_PLAN.md)用于跟踪工程进度、正式实验和后续授权。

## Windows 快速启动

准备 Python 3.13、uv、Node.js 22.12+ 和 npm。已在 Python 3.13.3、uv 0.12.1、Node.js 24.15.0、npm 11.12.1 下验证。在仓库根目录使用 PowerShell 执行以下命令。

```powershell
.\system\scripts\setup.ps1
.\system\scripts\start.ps1
```

首次安装需要联网获取软件依赖。已有依赖和前端构建时直接执行最后一条启动命令。打开[课程首页](http://127.0.0.1:5050/)读取本机现有发布，按作者确认的单项任务进行验收。[环境检查](http://127.0.0.1:5050/health)用于核对服务连接。按 Ctrl+C 停止服务。

初次安装且尚无课程发布时，可按[独立目录离线演示](system/docs/WEB.md#离线演示)生成合成课程。修改前端后运行 `system/scripts/check.ps1` 检查及构建，或使用开发服务器。

## 工程入口

- [安装、配置、调试与测试](system/README.md)
- [网页发布、原页预览与浏览器自验](system/docs/WEB.md)
- [融合、研究分析和 X01 离线自验](system/docs/RESEARCH.md)
- [分源构图、合成演示与快照校验](system/docs/SOURCE_GRAPHS.md)
- [模型调用、离线演示和预算控制](system/docs/MODEL_CALLS.md)
- [课程资料预处理与原文定位](system/docs/PREPARATION.md)
- [数据契约、公开接口和样例验证](system/docs/DATA_CONTRACTS.md)
- [模块职责与数据流](system/docs/ARCHITECTURE.md)
- [旧版复用记录](system/docs/MVP_MIGRATION.md)
- [变更记录](system/docs/CHANGELOG.md)

公开仓库仅维护工程文件。课程原件、任务书、内部设计稿、本地配置、模型请求与实验结果留在本机。提交前核对 `git diff --cached --stat`，不要强制加入被忽略的文件。
