# 本地自测记录

自测脚本：`checks/selfcheck.py`。三组输入全部合成，不访问正式案例，不伪造得分。

## 运行方式

```bash
python checks/selfcheck.py <workdir>
```

## 最近一次运行（2026-12-12）

- 结果：**PASS=31，FAIL=0**（31 项断言全部通过）。
- 工作目录（运行时产物）：`<workdir>`，本轮本地在系统临时目录下生成并随后清理。

## 覆盖内容

1. 正常路径：零值、负值、空值、乱序系列、y 单位倍率 10、误差线、显著性标记。
   - 产出 chart.svg / chart.png / chart.pdf / chart.spec.json / chart.mapping.json / result.json / provenance.json。
   - SVG 分层齐全；反算校验通过；空值 Drug@Mid 记录为缺失且不画图元；单位倍率反算回到源值 3.2。
2. 变更路径：改值重绘（Ctrl@Low → 9.9，反算 9.9）+ 改配色（数值不变比对通过，SVG 用新颜色）。
3. 异常路径：缺值列、缺数据文件、空表、坏 JSON 分别落 `failed`/`blocked` 并写 result.json，不崩溃。

## 未验证项（如实声明）

- 未用正式三案例与白板对照运行；平台固定案例由组织方运行。
- 复杂 PDF 版面表格的自动列对齐仅作兜底，需人工核对。
- 箱线图/热图以区间或颜色编码，像素反算不适用，校验按编码记录并注明。
