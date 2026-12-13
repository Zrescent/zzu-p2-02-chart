---
name: source_value_chart
description: 科研数据图表生成与编辑。从真实表格/统计结果/实验记录抽取实体、关系与数据，按任务要求生成或编辑柱状图、折线图、散点图、箱线图、热图或组合图，交付分层可编辑 SVG、真实 PNG 与 PDF，并建立图元↔源数据行列的双向映射与反算校验；样式与数据分离，改值重绘后反算、改配色后确认数值不变。适用于"科研数据图表生成与编辑/科研绘图"类任务，不负责统计方法本身的选择与显著性计算是否成立。
---

# source_value_chart — 科研数据图表生成与编辑

本 Skill 把"读源数据 → 出图 → 调样式 → 校验标注 → 交付可编辑文件"走成一条可复核的链路。
核心约束：**图面只表达材料已给出的统计量与标注，不代选统计检验**；图上的每个图元都能回到源数据字段，每条轴刻度、单位、误差线、显著性、图例与颜色都能说明来源。

## 触发条件

任务要求依据科研材料生成或编辑**数据图表**，且交付物含**可编辑源文件**与**目标导出件**时使用。
本 Skill 负责：数据图表生成、样式调整、标注校验、源数据关联、可编辑矢量导出。
本 Skill 不负责：统计方法选择与显著性计算是否成立（由数据分析方向负责）、实验方案设计。

## 输入发现（在评测环境中）

评测器把 Skill 装在 `/skills/weekly-skill`，原始输入在 `/input`：

- `/input/case.json` — 含 `case_id` 与 `output_contract`（必须原样保留全部字段）。
- `/input/task.md` — 任务说明：要画什么图、哪些列是值/误差、轴与单位、显著性来源、目标格式与约束。
- `/input/` 下的数据表（`.csv/.tsv/.txt/.xlsx`）与论文 PDF 及附件。**以真实材料为准**，不凭题名、领域标签或预设文件名补造内容。

临时工作在 `/app/work`，最终成果与 `result.json` 放在 `/app/output`。单次预算 64 次模型请求、900 秒、每次含推理 ≤16384 tokens，**尽早落盘首版 result.json，再增量改进**。

## 执行顺序

### 第 0 步：建立检查表（先写，再动手）

从 `task.md` 与材料中抽取并列出：

1. 原始材料清单、文件版本（路径 + SHA-256 + 大小）、编辑范围、**禁止改动项**、目标格式。
2. 实体（基因/蛋白/物种/化合物等）的正确拼写与来源定位。
3. 图表类型、系列（series）、类别（category）、值列、误差列、显著性来源。
4. 轴标签与单位、单位倍率、刻度范围、缺失值、类别顺序、误差线含义（SD/SEM/CI/range/IQR，必须来自材料，否则标 `unknown`）。
5. 样式：配色、字号、线宽、图例位置、面板布局、留白、dpi、字体。
6. `output_contract` 逐字段，明确交付物。

**发现冲突时保留证据与限定词**：同一数字出现两个版本时，记录两个来源与差异，在 result 的 uncertainty 里说明，不擅自选一个。

### 第 1 步：读取材料并抽取数据与规格

- 读 `case.json`：取 `case_id` 与 `output_contract`（原样保留）。
- 读 `task.md`：确定图型、系列/类别/值/误差/显著性、轴与单位、样式约束。
- 读数据表：优先 CSV/TSV/XLSX；PDF 表格用 `pdftotext -layout` 抽取，再人工核对列对齐（复杂版面不靠自动切分）。
- 判断每列的取值类型（数值/类别/实体名），**空值、缺失标记保留为缺失**，不插补、不猜测统计量。
- 记录变换（行过滤、列重命名、单位换算、类别排序）到 provenance。

### 第 2 步：写 `chart_spec.json`（数据/样式分离）

把抽取结果写成图表规格，放在 `/app/work/chart_spec.json`（也可直接放 `/input`）。规格字段：

```json
{
  "chart_type": "bar_grouped",            // bar | bar_grouped | line | scatter | box | heatmap
  "title": "…",
  "category_col": "Group",
  "category_order": ["Vehicle", "Low", "Mid", "High"],
  "value_col": "Ctrl",                    // 单系列时用；多系列用 series
  "series": [
    {"id": "ctrl", "label": "对照组", "value_col": "Ctrl", "order": 0,
     "error": {"column": "SE_Ctrl", "meaning": "sem", "note": "材料注明 mean±SEM"}}
  ],
  "x": {"label": "分组"},
  "y": {"label": "相对表达量", "unit": "a.u.", "unit_multiplier": 1.0, "scale": "linear"},
  "significance": [
    {"label": "*", "between": ["Low", "High"], "source": "正文第3段：P=0.032, t 检验"}
  ],
  "style": {"width_px": 1600, "height_px": 1000, "dpi": 300, "palette": ["#1f77b4", "#d62728"]},
  "table_ref": "<数据表相对路径>",
  "source_note": "数据来源与版本说明"
}
```

**规格规则**：

- `category_order` 为空时按源表首次出现顺序；指定时严格按给定顺序（乱序系列不自动重排）。
- 误差线含义只能取材料给出的 SD/SEM/CI/range/IQR；未给出填 `"meaning": "unknown"` 并在 `note` 说明。非对称误差用 `lower_col`/`upper_col`。
- `unit_multiplier` 表示"源单位 → 显示单位"的换算（如 mg→µg 写 1000）。图元按源值绘制，刻度标签乘以倍率显示。
- 显著性标记只引用材料给出的符号/水平与来源定位，不代选检验。
- 颜色、字号、线宽等**只写在 style**，与数据分开。

### 第 3 步：运行本包（可执行的最小实现）

`run.py` 完成"读表 → 建映射 → 绘制分层 SVG → 导出 PNG/PDF → 反算校验 → 写 result"。

```bash
python /skills/weekly-skill/run.py \
  --input /input --output /app/output --work /app/work \
  [--spec /app/work/chart_spec.json] [--table /path/to/data.csv] [--case-id <id>]
```

`--input` 未指定时自动读 `/input` 下 `case.json`/`task.md`/数据表/`chart_spec.json`。
优先让 `run.py` 走通；它失败时按第 4 步的分支修复，不要绕过反算校验。

### 第 4 步：改值 / 改配色（编辑与验证）

- **改值重绘**：`--edit-values edits.json`，`edits.json` 形如 `{"values":[{"row":3,"col":"Ctrl","to":9.9}]}`。改值后保留原表，写修改版 `table_edited.csv`，重新绘制并**反算图元数值与源值比较**。
- **改配色**：`--recolor recolor.json`，`recolor.json` 形如 `{"colors":{"ctrl":"#00aa00"}}`。只改颜色，**校验数值不变**（反算值前后比对）。若数值发生变化，必须报告并修复，不能交付。
- 任何编辑都从真实原稿副本开始，记录前后差异、理由、未改内容与回退方法。

### 第 5 步：核对导出件

- SVG：分层（`svc-metadata/background/grid/axes/series-*/errors/significance/legend/annotations`），每个图元带 `data-source-row`、`data-source-col`、`data-source-value`、`data-display-value`、`data-series`、`data-category`、`data-kind`。
- PNG：真实位图（默认 300 dpi），检查尺寸、分辨率、裁切、重叠与小尺寸可读性。
- PDF：矢量、文字可选中（`pdftotext` 可提取），中文不转方框。
- 用 `read_image` 或打开成品目视核验，不把文件存在当作科学正确。

### 第 6 步：写 result.json 与 provenance

`result.json` 必须：

- 保留 `case_id` 与 `output_contract` **全部原始字段**。
- 写明 `status`：`ok`（全通过）/ `partial`（部分完成，列出缺口）/ `failed`（执行失败）/ `blocked`（缺材料）。
- `result`：主结果、图表类型、映射数量、反算校验结果、导出检查。
- `files`：可编辑源文件、导出件、规格、映射清单的路径与角色。
- `sources`：文件版本（路径 + SHA-256 + 大小）。
- `uncertainty`：缺材料、无法判定、执行失败、缺失值、log 轴非正值等分别说明。
- `changes`：改值/改色/编辑的前后差异。
- `confirmations`：人工确认事项（如轴标签/单位/误差线含义来源）。

`provenance.json` 记录全部操作与源文件版本指纹。**产物从实际文件生成，复查路径可打开。**

## 失败分支

| 情形 | 处置 | status |
|---|---|---|
| 无 `chart_spec.json` | 从 task.md/材料抽取后重跑；抽不出则写明缺什么 | blocked |
| 无数据表 | 报告缺表 | blocked |
| 空表/无类别/缺值列 | 写失败结果，说明具体缺列 | failed |
| 反算校验不通过 | 定位 `verify.issues`，修正映射或图元后重跑 | partial/failed |
| 中文变方框 | 确认字体栈（见 `svc/fonts.py`），优先 Noto Sans SC / Microsoft YaHei / SimHei | partial |
| cairosvg 不可用 | 用 matplotlib 兜底导出，标注 exporter 与局限 | partial |
| log10 轴有非正值 | 不绘制，记录为缺失并在 uncertainty 说明 | partial |

## 脚本接口

| 文件 | 作用 |
|---|---|
| `run.py` | 主入口，参数 `--input/--output/--work/--spec/--table/--case-id/--recolor/--edit-values/--stem` |
| `svc/spec.py` | ChartSpec 数据模型与校验（数据/样式分离） |
| `svc/tableio.py` | 读 CSV/TSV/XLSX/PDF 表，保留源行号与缺失值 |
| `svc/mapping.py` | PlotContext 坐标换算 + ValueMapping 双向映射 |
| `svc/svgbuild.py` | 分层 SVG 构建，图元带 data-* 溯源属性 |
| `svc/exporters.py` | SVG→PNG/PDF（cairosvg 优先，matplotlib 兜底） |
| `svc/verify.py` | 从 SVG 几何反算数值并与源值比较；改色数值不变校验 |
| `svc/result.py` | 组装 result.json / provenance.json |
| `svc/fonts.py` | 中文字体回退检测 |

依赖见 `requirements.txt`（numpy、matplotlib、pandas、Pillow、cairosvg、PyYAML）。运行时用 `python -m pip install -r requirements.txt` 安装；缺 cairosvg 时自动降级并标注。

## 输出与复核

- 交付：`chart.svg`（分层可编辑，含溯源）、`chart.png`、`chart.pdf`、`chart.spec.json`、`chart.mapping.json`、`result.json`、`provenance.json`。
- 复核：`result.json` 里 `verify.ok` 为真、`verify.points` 逐点反算值与源值一致、导出检查记录 PNG 尺寸与 PDF 文本可提取、`sources` 有版本指纹。
- 本地自测：`python checks/selfcheck.py <workdir>` 跑正常/变更/异常三组，31 项断言应全通过。合成输入与日志放 `checks/`，不冒充正式案例。
