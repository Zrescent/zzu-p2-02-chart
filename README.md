# source_value_chart

科研数据图表生成与编辑 Skill：从真实表格出图，交付分层可编辑 SVG、真实 PNG/PDF，
建立图元↔源数据行列双向映射与反算校验；样式与数据分离，改值重绘反算、改配色数值不变。

## 最小调用示例（示意，非正式案例）

准备输入目录（含 `chart_spec.json` 与 `data.csv`，见 `examples/`），然后：

```bash
# 1. 安装依赖
python -m pip install -r requirements.txt

# 2. 正常出图
python run.py --input examples/input --output examples/output --work /tmp/svc_work --case-id demo

# 3. 改值重绘并反算（edits.json 见 examples/）
python run.py --input examples/input --output examples/output_edit \
  --work /tmp/svc_edit --case-id demo --edit-values examples/edits.json

# 4. 改配色并确认数值不变
python run.py --input examples/input --output examples/output_color \
  --work /tmp/svc_color --case-id demo --recolor examples/recolor.json

# 5. 本地自测（正常/变更/异常三组，31 项断言）
python checks/selfcheck.py /tmp/svc_selfcheck
```

输出：`chart.svg`、`chart.png`、`chart.pdf`、`chart.spec.json`、`chart.mapping.json`、`result.json`、`provenance.json`。
`examples/` 下为**示意输入与预期输出说明，非正式案例结果**。

完整工作流、触发条件、输入发现、失败分支与复核办法见 `SKILL.md`；
好任务/好作品/好效果的提交说明见 `SUBMISSION.md`。
