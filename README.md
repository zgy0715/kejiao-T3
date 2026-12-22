# 课程知识图谱系统

基于大模型知识抽取的课程知识图谱系统设计与实现 · 选题三

**Phase 7 开发中 · 0.7.3**　支持[课程总览与只读历史图谱](system/docs/WEB.md)、[本地资料阅读](system/docs/CHAPTER_AUDIT.md)、[编号引用与分源构图](system/docs/SOURCE_GRAPHS.md)和 [X01 复核估价](system/docs/RESEARCH.md)。已在本机完成真实小样本双源试跑，整讲、整章及中期实验待验。公开演示只使用合成数据。

## Windows 快速启动

准备 Python 3.13、uv、Node.js 22.12+ 和 npm。已在 Python 3.13.3、uv 0.12.1、Node.js 24.15.0、npm 11.12.1 下验证。在仓库根目录使用 PowerShell 执行以下命令。

```powershell
.\system\scripts\setup.ps1
Push-Location system
.\.venv\Scripts\python.exe -m kg_pipeline web-demo
Pop-Location
.\system\scripts\start.ps1
```

首次安装需要联网获取软件依赖。浏览器打开 [学习页](http://127.0.0.1:5050/) 选择“二分查找”，或进入[研究页](http://127.0.0.1:5050/insights)。[环境检查](http://127.0.0.1:5050/health) 单独保留。按 Ctrl+C 停止。以后只需执行最后一条启动命令。演示命令会切换该课的试跑指针，历史版本仍可选择。修改前端后先运行 `system/scripts/check.ps1` 重新构建，或使用开发服务器。

## 工程入口

- [安装、配置、调试与测试](system/README.md)
- [网页发布、原页预览与浏览器自验](system/docs/WEB.md)
- [融合、研究分析和 X01 离线自验](system/docs/RESEARCH.md)
- [分源构图、合成演示与快照校验](system/docs/SOURCE_GRAPHS.md)
- [模型调用、离线演示和预算控制](system/docs/MODEL_CALLS.md)
- [课程资料预处理与原文定位](system/docs/PREPARATION.md)
- [数据契约、公开接口和样例验证](system/docs/DATA_CONTRACTS.md)
- [开发阶段与验收](system/docs/DEVELOPMENT_PLAN.md)
- [模块职责与数据流](system/docs/ARCHITECTURE.md)
- [旧版复用记录](system/docs/MVP_MIGRATION.md)
- [变更记录](system/docs/CHANGELOG.md)

公开仓库仅维护工程文件。课程原件、任务书、内部设计稿、本地配置、模型请求与实验结果留在本机。提交前核对 `git diff --cached --stat`，不要强制加入被忽略的文件。
