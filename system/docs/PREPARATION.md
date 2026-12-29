# 课程资料预处理

Phase 2 对应 FR01、FR02。 Phase 7.6.1 经作者批准在原有解析基础上实施[正式课程资料整理](FORMAL_MATERIALS.md)，逐份核查两门课，并自动生成按课程和章节的本机清单。所有输出仅供本地开发。prepare 不调用模型，不修改原始文件，不切换学习或研究发布版本。命令只读取本地材料和显式登记的规则。

Phase 7.5.2 已增加独立的 [audit-structure 结构化资料解析与核查](STRUCTURED_PREPARATION.md)。包含数学公式、文档对象、表格、代码、字幕语义阅读区间以及来源定位。两门课程完成真实离线验证，已有 Phase 2 预处理和历史发布保持兼容。

## 运行

在 system 目录执行下列 PowerShell 命令。首次安装或从旧版升级时先运行 `.\scripts\setup.ps1`。

```powershell
.\.venv\Scripts\python.exe -m kg_pipeline prepare
$version = (Get-Content -LiteralPath '.\data\manifests\prepared.json' -Raw | ConvertFrom-Json).dataset_version
$folder = Join-Path '.\data\processed' $version
Get-Content -LiteralPath (Join-Path $folder 'quality.md') -Encoding UTF8
```

默认输入根目录为 system 的上级，计划文件为数据根下的 `manifests/prepare.local.json`。以上查看命令使用默认数据目录，自定义 KG_DATA_DIR 时请调整。未提供本地材料的克隆可直接运行合成测试。实际课程配置、讲次映射和原文均不在公开仓库。

### 新建本地计划

复制[合成模板](../configs/prepare.example.json)到数据目录的 manifests 下，按本地目录、课件、字幕和教学内容修改。也可以显式指定输入根目录及计划。

```powershell
.\.venv\Scripts\python.exe -m kg_pipeline prepare --root .\data\raw --plan .\data\manifests\prepare.local.json
```

- courses 的键是课程命名空间。slides、subtitles 为根目录内的资料目录，递归查找 PPTX、旧 PPT 和 SRT。同一课程内用唯一文件名登记。decks 映射文件名到候选章节代号，不能仅靠课件数量推断章节。
- lectures 的键是完整字幕文件名，值是按原条目序号递增的教学段。first、last 均包含端点，last 缺省至末条。chapter 可为空，pages 为若干组文件名、起页、止页，页码从 1 起，可跨文件、可重叠。basis 保存依据。未匹配的区间自动保留并标记待核。
- 同一次开发试跑只能选择一讲中的若干段。仅标记 trial 为 true 的段及其对应页进入候选包。没有试跑段时，trial.json 为空数组，无需执行候选包校验。
- terms 按课程分别登记标准词、别名、易错写法、上下文触发词、禁用条件和依据。仅处理字幕，不用 PPT 补写字幕。glossary_version、整份计划和输入文件哈希共同影响数据版本。
- 可在顶层 hashes 登记全部相对文件路径（斜杠分隔）到 SHA-256 的映射。登记后，文件集合或内容发生变化时需重新检查映射。未登记时仍计算所有文件的哈希。
- 退出码 0 表示准备成功，1 表示有文件处理失败，2 表示配置、文件系统或映射错误。旧 PPT 只登记，不参与正文处理。失败不会切换最近成功的数据指针。

## 核查与定位

| 文件 | 内容 |
|---|---|
| manifests/prepared.json | 当前成功的数据版本和校验清单摘要 |
| manifests/last-check.json | 最近一次进入文件检查或映射阶段的报告 |
| processed/版本/quality.md、quality.json | 人可读汇总与逐文件检查详情、教学段依据、待核清单 |
| assets.json、lectures.json、plan.json | 资料、讲次和本次实际使用的计划 |
| originals.jsonl、issues.jsonl | 每页和每条的原始文字、图像引用、时间及异常位置 |
| chunks.jsonl、offsets.jsonl | Phase 1 Chunk 及同 ID 的字符映射、教学段、分句长度或候选讲次 |
| edits.jsonl | 语气词清理、术语修订、保留歧义的规则、理由、文件和原文位置 |
| trial.json、checksums.json | 本地开发候选数据包、各文件 SHA-256 |

课件按演示顺序读取幻灯片正文，包括组合对象与表格中的文字。每页单独处理，超过 4000 个码点优先按段落切分，超长单段再硬切。图片按实际页面关联，位图解码检查，矢量资源另记待核。无文本页保留原始记录，不补造知识。此步骤不做 OCR、整页渲染、母版与备注抽取。

字幕保留原条号、毫秒时间及多行文字，行尾统一为 LF。相邻空档至少 120 秒、序号不连续、空条和教学段边界均隔断合并。未确定章节的条目逐条处理。仅删除独立语气词，保留否定、数值和代码。易错词使用同条前后各 32 个码点的上下文，命中禁用项、多个规则冲突或缺少依据时保留原文。分句目标 350、上限 600，按原序组装为不重叠的至多 3500 字抽取块。字幕空档无法单独证明漏录，技术解析成功也不证明课程完整。

从 Chunk 的清洗文本回查原文时，传入同一 chunk_id 的记录和映射，按 Unicode 码点取左闭右开的区间。变长修订内的局部命中返回整个被替换的原词。以下示例在 system 目录执行。

```python
import json
from pathlib import Path
from kg_pipeline.preparation.segments import trace

data = Path("data")
version = json.loads((data / "manifests/prepared.json").read_text("utf-8"))["dataset_version"]
folder = data / "processed" / version
with (folder / "chunks.jsonl").open(encoding="utf-8") as chunks, (folder / "offsets.jsonl").open(encoding="utf-8") as offsets:
    chunk, mapping = json.loads(next(chunks)), json.loads(next(offsets))
    evidence = trace(chunk, mapping, 0, len(chunk["text"]))
    print(evidence["page_refs"], evidence["time_refs"])
```

有试跑段时可运行 `.\.venv\Scripts\python.exe -m kg_pipeline validate (Join-Path $folder 'trial.json')`。程序会核验引用与数据结构。真实教学归属、校时、课堂投影可见性及实验可比性须另行核实。禁止把含本地路径、原文、个人信息的输出直接加入公开仓库或直接发送给模型。
