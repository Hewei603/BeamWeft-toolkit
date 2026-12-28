# BeamWeft Agent Toolkit 0.3.0

[![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![Website](https://img.shields.io/badge/Website-beamweft.com-0ea5e9.svg)](https://beamweft.com/skills/beamweft-agent-toolkit/)

**开源免费（Apache-2.0）：将 BeamWeft 完整的 64 项确定性光学与激光系统仿真求解器、内置出版级光学可视化模块，以及 `.beamweft` 工程导出能力封装为标准 MCP + Skill + CLI 工具包，零激活一键接入任意 Agent IDE（Antigravity、Codex、Claude Code、WorkBuddy、TRAE、DeepSeek Harness 等）。**

> **配套桌面全栈工作台**：[Tundracally/BeamWeft](https://github.com/Tundracally/BeamWeft) · **独立数值基准**：[Tundracally/beamweft-benchmarks](https://github.com/Tundracally/beamweft-benchmarks)<br>
> 两个模式共享同一套确定性物理内核与 `.beamweft` 工程格式——用户既可以在桌面工作台手工搭光路，也可以把任务文件直接交给装有本 Toolkit 的宿主 Agent 自主求解与出图，再把生成的 `project.beamweft` 拖回桌面端微调。

---

## 设计理念：聊天框即唯一入口

图形界面再完善，也天然受限于菜单与固定流程。许多激光与光学任务的真实起点是一堆杂乱资料——导师/客户的任务说明、器件手册 PDF、库存 Excel、功率曲线 CSV、相机光斑截图。

安装 BeamWeft Agent Toolkit 后：
1. **零强制流程**：Skill 只向宿主 Agent 说明工具边界与关键光学物理约束，不写死步骤；
2. **宿主 Agent 自主编排**：用户把资料放进文件夹并在聊天框说明目标，Agent 自主解析需求、查材料色散、检索求解器 Schema、反复迭代计算并交叉验算；
3. **确定性数值与可复核交付**：所有光学数值均由本地 Python/NumPy/SciPy 确定性引擎算出，自动沉淀原始 JSON 回执、出版级 SVG/PNG 图件，以及可在 BeamWeft 桌面工作台直接打开编辑的 `project.beamweft`。

---

## 核心组成与架构

```text
宿主 Agent IDE (Antigravity / Codex / Claude Code / WorkBuddy / TRAE / DeepSeek ...)
  ├── Skill (skills/beamweft/SKILL.md + references/physics-boundaries.md)
  │     └── 声明 13 项工具边界与物理建模注意事项（零脚本式硬性流程）
  └── MCP Server / CLI (runtime/beamweft.py, stdio JSON-RPC & 完整对称 CLI)
        ├── 确定性物理引擎（64 项注册求解器 + ABCD 腔/单程/环形腔 + 1D/2D 扫参 + 离线材料库 + SystemChain 全链路）
        ├── 内置光学可视化模块 (runtime/visualizer.py, 纯 Python + NumPy + Pillow, 零 Matplotlib 依赖)
        └── 产物导出器 (result.json / SVG & PNG 图件 / project.beamweft)
```

---

## 13 项工具清单（MCP 与 CLI 完整对称）

| MCP 工具 | CLI 等价命令 | 功能与自动可视化产物 |
|---|---|---|
| `beamweft_capabilities` | `capabilities [--schema]` | 查看工具箱与引擎版本、工具清单、物理单位（`mm`、`nm`、`W`、`J`、`deg`） |
| `beamweft_catalog` | `catalog [--category C] [--query Q]` | 浏览或按分类/关键词检索全部 **64 项确定性物理求解器** |
| `beamweft_schema` | `schema <target>` | 按需拉取任意求解器或 `optical_project` / `optical_scan_1d` / `optical_scan_2d` / `system_chain` 的精确 JSON Schema |
| `beamweft_materials` | `materials [name] [--wavelength NM]` | 列出内置 Sellmeier/Cauchy 色散材料，或计算指定波长下的复折射率 `n`/`k`、有效波段与文献出处 |
| `beamweft_run` | `run <model.json\|-> [--output DIR]` | 求解单程 / 驻波腔 / 环形腔工程（支持入射路径、观察面、端口网络）；自动导出 `layout.svg`、`profile.svg`、`overview.png`（可选 `matplotlib`）与 `project.beamweft` |
| `beamweft_scan` | `scan <scan.json\|-> [--mode 1d\|2d]` | 1D 或 2D 近轴参数扫参；自动导出 `scan.svg`（1D 稳定区 `\|m\|<1` + 光斑双子图，或 2D T&S 稳定窗口热图） |
| `beamweft_study` | `study <method> <inputs.json\|-> [--file K=P]` | 直调全部 64 项确定性物理求解器；自动导出 `chart.svg`（1D 曲线）、`intensity.svg` / `intensity.png`（二维光场热图）与 `project.beamweft` |
| `beamweft_chain` | `chain <graph.json\|-> [--output DIR]` | 执行多段全链路 `SystemChain`（`LayoutNode` + `StudyNode` + `ChainEdge` + `PhysicalLink` + 2D 空间快照）；自动导出 `chain_layout.svg`、`chain_profile.svg`、`receiver-*.svg`/`.png` 与 `project.beamweft` |
| `beamweft_render` | `render <dir\|json> [--kind K] [--theme light\|dark]` | 对任意已保存的运行目录或 JSON 产物重新渲染出版级 SVG/PNG（含 `overview` 综合总图），支持切换 `light`（论文/报告）与 `dark`（工作台/PPT）双主题及自定义标题 |
| `beamweft_example` | `example [--output DIR]` | 运行内置高斯薄透镜基准校验并导出示例图件 |
| `beamweft_inspect_package` | `--inspect-package FILE.beamweft [--extract-to DIR]` | 读取桌面端或工具箱保存的 `.beamweft` 工程修订、整机链、研究与附件 |
| `beamweft_license_status` | `license status` | 查看版本状态（Apache-2.0 开源版默认已解锁全部求解器，无需激活） |
| `beamweft_license_activate` | `--activate FILE.beamlicense` | 历史兼容接口（开源版无需调用） |

---

## 内置光学可视化模块（`runtime/visualizer.py`）

无需额外安装 `matplotlib` 或浏览器渲染器，即可离线生成出版级矢量 SVG 与无损 PNG：

- **实体光路总图（`layout.svg`）**：平面/凹面/凸面反射镜（含背衬影线与斜入射角 `aoi_deg`）、凹凸薄透镜、曲面厚透镜、折射率晶体/增益介质、GRIN、孔径光阑、观察面、真实 380–780 nm 光谱色/冷腔银灰光束包络、T（实线）/S（虚线）像散分离、束腰标注与自动防重叠错位标签；
- **定量光束半径曲线（`profile.svg`）**：T/S 切向与弧矢轴向光斑半径 `w(z)` 曲线，自动保留截面跳变断点；
- **1D / 2D 扫参图谱（`scan.svg`）**：1D 腔稳定因子 `m = (A+D)/2` 阴影稳定带与输出光斑双图联动；2D 参数网格 T&S 双稳 / 单平面稳 / 失稳 / 越界热力图及稳定占比；
- **1D 物理曲线（`chart.svg`）**：SHG/SFG/拉曼转化、薄膜 TMM 反射/透射谱、径向温升、焦散 M² 拟合、主动调 Q 脉冲波形等；
- **2D 横向光强热图（`intensity.svg` + `intensity.png`）**：自动覆盖全部 10 项 2D 栅格/相干衍射/焦面/接收面研究，采用 Inferno 感知均匀伪彩色，叠加 2σ 椭圆与束心十字准星，同时提供带矢量坐标轴/色条的 SVG 与可直接插图的独立 PNG；
- **全链路多段总图（`chain_layout.svg` / `chain_profile.svg`）**：按段展开多波长光束包络与轴向半径曲线，冷腔预览与传播光自动区分着色。

---

## 覆盖的 64 项确定性物理求解器

| 领域 | 代表能力 |
|---|---|
| 近轴光学与谐振腔 | 单程 / 驻波腔 / 共面环形腔 ABCD（与 reZonator 2 双精度一致）、T/S 斜入射像散、1D/2D 扫参、腔型搜索、高阶 Hermite–Gaussian 腔模 |
| 热光与耦合热腔 | 端泵/侧泵径向热传导与热焦距估算、`coupled_laser_scan`、`scan_saved_thermal_cavity`、横模热耦合 |
| 激光动力学与放大 | CW 饱和输出、Findlay–Clay / Caird 腔损耗反推、主动调 Q 速率方程、Frantz–Nodvik 脉冲放大与表面通量损伤裕度 |
| 非线性频率转换与晶体 | 单轴/双轴相位匹配（KTP/LBO/BBO/KDP 等）、单程 SHG / SFG / 拉曼与级联拉曼、二维相干非线性场传播 |
| 薄膜镀膜与材料色散 | 离线 Sellmeier / Cauchy 复折射率数据库、传递矩阵法（TMM）多层介质膜反射/透射/群延迟色散 |
| 标量衍射与光线追迹 | 基于 FFT 的标量 Fresnel 衍射传播、焦面光强分布、光线束追迹与孔径裁剪 |
| 实验测量数据拟合 | 焦散 M² 拟合、功率曲线阈值/斜率拟合、相机光斑图像二阶矩（D4σ）分析与光斑对比 |

---

## Windows 一键安装（完全免费，无需激活）

下载 [BeamWeft-Agent.pyz](https://github.com/Tundracally/BeamWeft/releases/download/v1.9.2/BeamWeft-Agent.pyz)（Toolkit 0.3.0，内置 BeamWeft 1.9.2 引擎）。可用[发布校验文件](https://github.com/Tundracally/BeamWeft/releases/download/v1.9.2/SHA256SUMS.txt)核对 SHA-256。请在 [官网工具箱页](https://beamweft.com/skills/beamweft-agent-toolkit/) 选择宿主，或在安装包所在目录执行对应命令。

```powershell
py -3 .\BeamWeft-Agent.pyz --agent antigravity
```

| 宿主 Agent IDE | `--agent` 参数 | 自动接入内容 |
|---|---|---|
| Antigravity | `antigravity` | 自动合并 `~/.gemini/config/mcp_config.json` 并安装 Skill 到 `~/.agents/skills/beamweft/` |
| Codex / Claude Code | `codex` / `claude` | 自动注册用户级 MCP 与 Skill |
| WorkBuddy | `workbuddy` | 自动合并 `~/.workbuddy/mcp.json` |
| TRAE | `trae` | 生成可直接导入的 `mcp.json` 与便携 Skill |
| DeepSeek Harness | `deepseek` | 生成 `deepseek-mcp.yaml` 与便携 Skill |
| 其他本地 stdio 宿主 | `other` | 生成标准 `mcp.json` 与便携 `skills/beamweft/` |

---

## 源码开发、测试与打包

需配合 [BeamWeft 主仓库](https://github.com/Tundracally/BeamWeft) 作为共享确定性引擎源码（默认自动查找同级目录 `../workbench` 或通过 `--engine-source` 指定）：

```powershell
# 1. 运行全量 13 工具 MCP + 可视化 XML 校验测试
..\workbench\backend\.venv\Scripts\python.exe -m unittest -v runtime/test_toolkit.py

# 2. 运行分发与站包安全边界测试
..\workbench\backend\.venv\Scripts\python.exe -m unittest -v test_distribution.py

# 3. 打包单文件开源免费安装包（保留 Cython 加速，无需许可证）
py -3 build.py release/BeamWeft-Agent.pyz --engine-source ..\workbench --compile-core
```

---

## 目录结构

```text
BeamWeft-toolkit/
├── runtime/
│   ├── beamweft.py          # 13 项 MCP 工具 + 完整对称 CLI 入口
│   ├── visualizer.py        # 内置出版级光学可视化模块（SVG + PNG，亮/暗双主题）
│   ├── profile_plot.py      # 兼容导出层
│   ├── source_checkout.py   # 主引擎源码定位
│   ├── test_toolkit.py      # 端到端 MCP 协议、64 求解器与可视化自检
│   └── requirements.txt     # 最小运行依赖（numpy/scipy/pydantic/sqlalchemy/pillow/mcp/cryptography）
├── skills/beamweft/
│   ├── SKILL.md             # 面向任意宿主 Agent 的零束缚技能说明
│   └── references/physics-boundaries.md  # 物理假设、单位与边界速查
├── site/                    # 工具箱展示页静态资源
├── build.py                 # 确定性白名单打包器（生成开源免激活 BeamWeft-Agent.pyz）
├── install.py               # 跨 Agent 一键安装与自检器
├── launch.py / verify.py    # 统一启动器与安装前 stdio 握手验证
├── distribute.py            # 分发清单与网站包生成器
├── install-agent.ps1        # Windows 引导安装脚本
├── LICENSE / NOTICE         # Apache-2.0 开源协议
├── VERSION                  # 当前版本：0.3.0
└── README.md
```
