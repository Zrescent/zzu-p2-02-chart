# 最小调用示例

`input/` 是**示意输入**：`chart_spec.json` + `data.csv` 演示最小可运行接口，
含零值、负值与多系列误差线。它们**不是正式案例，也不冒充正式案例结果**。

预期输出（仅示意）：

- `output/chart.svg` — 分层可编辑 SVG，柱体带 `data-source-*` 溯源属性。
- `output/chart.png` — 位图（按 style.dpi）。
- `output/chart.pdf` — 矢量 PDF，`pdftotext` 可提取文字。
- `output/result.json` — `status: ok`，`verify.ok: true`，保留 `case_id` 与 `output_contract`。
- `output/chart.mapping.json` — 图元↔源数据行列双向映射。

运行：

```bash
python ../run.py --input input --output output --work /tmp/svc_example --case-id demo
```
