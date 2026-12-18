# BeamWeft 弱模型考题集

用来回答一个问题：**一个便宜的 AI 助手（如 WorkBuddy 搭配廉价模型）装上 BeamWeft 之后，能不能不写胶水代码就把真实任务算对？**

每次改动 BeamWeft 接口之后都要重跑。分数不升的改动一律回滚。8 题全部通过就冻结这一版。

## 文件

| 文件 | 作用 |
|---|---|
| `tasks.json` | 8 道题：用户原话、答案键名与单位、容差、调用预算 |
| `build_reference.py` | 用 BeamWeft 计算标准答案，并与独立实现交叉核对；核对不通过会直接终止，不会写出错误答案 |
| `reference.json` | 生成的标准答案（含计算依据） |
| `fixtures/` | 考题附件（合成数据，已注明） |
| `grade.py` | 给一次运行打分，输出 Markdown 成绩表 |
| `runs/<标签>/<题号>/` | 每次运行的 `answer.json` 和 `meta.json`（不纳入版本库） |

## 评分（每题全部满足才算通过）

1. 所有数值落在容差内；
2. BeamWeft 调用次数不超过预算（3 次）；
3. 没有手写 Python 胶水脚本；
4. 没有数量级（单位）错误。

## 两种跑法

- **自动代理**：用最轻的子 Agent 模型、只给命令行工具，模拟廉价模型。`grade.py` 从它的对话记录中统计调用次数和胶水脚本。
- **真机抽查**：在 WorkBuddy + 国产廉价模型里粘贴 `tasks.json` 中的题目原话，把模型给出的数值填入 `runs/<标签>/<题号>/answer.json`（不填 `meta.json` 时只评答对与否）。

## 重建标准答案

```powershell
<workbench>\backend\.venv\Scripts\python.exe build_reference.py
```

## 已知数据问题（待决定）

内置的 `laser_media.json` 中 Nd:YVO₄ 发射截面为 1.14×10⁻¹⁸ cm²（Optogama 目录的“等效值”），而多数厂商数据表给的 π 偏振值是 2.5×10⁻¹⁸ cm²。考题 T2 的参考卡片采用 2.5×10⁻¹⁸ cm²。
