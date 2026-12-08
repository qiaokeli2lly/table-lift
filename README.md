# 复杂表格识别与内容理解流水线（Table-Lift）

面向真实业务文档（财务报表、报关单、质检报告、物流结算单、统计报表、日程表、设备参数表）的**复杂表格理解流水线**：输入图片或 PDF，输出表格结构（行列 + 合并关系）、指定单元格内容，以及加总/求差/比例/筛选/排序等轻量推理结果。

这套工程为「知乎知学堂大模型挑战赛 · 大模型复杂表格识别与内容理解」而写：**90 份文档 / 908 道题全自动作答**，一条命令产出可直接提交的 `submission.xlsx`，平台自动评测 **77.3 / 100**。

> 核心主张：**表格是对象，不是图片**。所有判定（列在哪、行在哪、值是多少、结构如何）都由表格自身的结构证据推导，模型只做弱信号补充，不做端到端"看图说话"。

---

## 为什么不是"截图丢给多模态大模型"

| 端到端 VLM | 本工程 |
|---|---|
| 幻觉数字、串行串列，无法定位错误来源 | 每个答案可回溯到「第几行、第几列、哪条证据」 |
| 合并单元格、多级表头经常塌陷 | 显式 `Grid → TableModel`，rowspan/colspan 一等公民 |
| 局部结构题只能整表输出，格式天然不合规 | 结构序列化器按题目范围裁剪，行列编号与合并范围严格对齐 |
| 换一份文档就重调提示词 | 规则化查询层，跨文档族稳定 |

模型（阿里云百炼 · 千问系列）只用在两处：版式复杂时补 OCR 文本、结构歧义时做一次复核投票。**答案的最终形态由规则层决定**。

---

## 架构：六层通用链

![六层通用链](docs/architecture.svg)

```
文件（pdf/png/jpg/webp）
   │
   ├─① intake      渲染 / 原生文字层 / PyMuPDF 网格 / OCR / VLM 转 HTML
   ├─② grid        Grid 对象：单元文本、坐标、rowspan/colspan、弱边框补线
   ├─③ model       TableModel：逻辑行列、表头层级、行标签、单位与量纲
   ├─④ query       单字段 / 数组 / 计数 / 属性 / 过滤 / 推理计算
   ├─⑤ structure   结构序列化：row_count / col_count / cells（含合并）
   └─⑥ delivery    题面格式对齐 → id/answer → submission.xlsx
```

关键设计：

- **双向锚点**：既用表头列名定位列，也用行标签反向校验，避免"读对了列、读错了行"。
- **表头继承**：多级表头按嵌套路径展开（`金额 / 2025年 / 销售额`），单位与百分比在路径上归一。
- **合并先解构再序列化**：内部一律用"左上角 + span"表示，输出时才按题目范围投影。
- **证据优先**：同一格子有多个候选值时，按「结构位置一致 > 数值可校验（合计/差额闭合）> 模型投票」排序。

详见 [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)。

---

## 快速开始

```bash
pip install -r requirements.txt

# 数据按 {data_dir}/files/*.pdf|png|jpg 与 {data_dir}/tests.xlsx 组织
python scripts/run_pipeline.py --data-dir ./data --out out/submission.xlsx
```

复现性说明（写在明面上）：完整质量需要**先有读数缓存**。设置 `DASHSCOPE_API_KEY` 后用默认 `warm` 模式跑一次，千问 OCR/VLM 的读数与网格会落到 `cache/`，之后加 `--replay` 即可离线复现、结果稳定。没有 key 时：PDF 文字层类文档（财务报表、附注、文档型 PDF）可凭几何+文本通道正常作答；纯图片文档无法起网格，会显式标 `unresolved`，不瞎猜。

```bash
# 只跑某几个文件，便于调试
python scripts/run_pipeline.py --data-dir ./data --files 023.pdf,045.jpg

# 出包后自检（行数 / id 唯一 / 空答案 / 结构 JSON 合法性 / cells 越界）
python src/tools/check_submission.py out/submission.xlsx --tests data/tests.xlsx
```

产物是两列 `id / answer` 的 `submission.xlsx`，数组与结构答案按 JSON 字符串写入。

---

## 目录

```
src/core/chain_table/   表格主链（143 个模块：网格、表头、查询、结构、格式）
src/core/chain_layout/  版式与切分（多表分栏、跨页、旋转）
src/core/chain_ocr/     OCR 侧信道（行框、列切分、投票纠错）
src/core/shared/        几何、模型适配、路径
scripts/run_pipeline.py 一条命令跑全量并出提交表
src/tools/              合规检查、文本层核对、结构维度修订
docs/                   架构、方法、合规边界、结果与失败模式
resume/                 简历项目条目（中/英）与面试追问
```

`src/core/` 共 182 个 Python 文件、约 3.4 万行，无第三方表格库依赖（不依赖 Camelot/Tabula），网格由 PyMuPDF + 自研补线构成。

---

## 结果与已知限制

全量 908 题（9 类题型），平台自动评测 **77.3 / 100**。题型分布与失败模式见 [`docs/RESULTS.md`](docs/RESULTS.md)。

已知限制，写在明面上：

- 横排（旋转 90°）的扫描件、文字层被错误编码的 PDF，取数置信度显著下降；
- 多表并排页面（研报一页四张表）依赖分栏检测，偶发把邻表行数算进本表；
- 答案"口径"（千分位、百分比、空值表示、局部结构题的行列维度）由评测方定义，工程侧只能按公开规范实现并做单变量实验校准。

---

## 合规边界

赛题要求「模型与工具必须来自阿里云云端产品」「答案必须程序生成」「不得按文件名、题号、页码模式或固定坐标猜测答案」。本工程对应三条硬约束：

1. 模型只走阿里云百炼千问系列（`qwen-vl-ocr` / `qwen3-vl-plus`），密钥只从环境变量读取；
2. 所有分支条件来自表格结构与题面语义，代码中不存在以文件名/题号为键的答案表；
3. 答案逐题由 `scripts/run_pipeline.py` 生成，可重跑、可 diff。

细节见 [`docs/COMPLIANCE.md`](docs/COMPLIANCE.md)。

---

## 许可

MIT，见 [`LICENSE`](LICENSE)。赛题数据与官方题面不随仓库分发。
