# 课程知识图谱系统

基于大模型知识抽取的课程知识图谱系统设计与实现 · 选题三

**Phase 5 · 0.6.0**　支持资料预处理、预算控制、双源三轮构图、融合、差异分析和独立复核。可用合成样例离线生成图谱、统计表和图表，无需密钥或课程原件。网页仍用于环境检查，真实模型与课程实验待验。

## Windows 快速启动

准备 Python 3.13、uv、Node.js 22.12+ 和 npm。已在 Python 3.13.3、uv 0.12.1、Node.js 24.15.0、npm 11.12.1 下验证。在仓库根目录使用 PowerShell 执行以下命令。

```powershell
.\system\scripts\setup.ps1
.\system\scripts\start.ps1
```

首次安装需要联网获取软件依赖。浏览器打开 [本地检查页](http://127.0.0.1:5050/)，应显示“本地环境已就绪”。按 Ctrl+C 停止。以后只需执行第二条命令。修改前端后先运行 `system/scripts/check.ps1` 重新构建，或使用开发服务器。

## 工程入口

- [安装、配置、调试与测试](system/README.md)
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
