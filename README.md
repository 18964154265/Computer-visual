# Air Lens｜城市空气质量可视分析

《数据可视化与智能交互》课程项目。仓库：<https://github.com/18964154265/Computer-visual>。

**在线演示：[computer-visual.vercel.app](https://computer-visual.vercel.app/)**（2026-12-09 发布；公开规则模式，无需登录）。[公网验证记录](evaluation/production-validation.json)。

## 当前实现

已完成可本地运行的原型，读取北京 12 个站点的 420,768 条真实小时记录，提供：

- 日期、站点、污染物、有效小时门槛及日期对齐筛选。
- 时间趋势、站点日期热力图、日均箱线图、气象散点及 Spearman 相关矩阵。
- 日期框选联动、热力单元格下钻、点选原始小时记录与分页。
- 有限中文规则查询：均值、站点比较、升降序排名、气象相关。
- 独立的问答范围、显式应用到图表、证据 JSON、日均 CSV、同版本重新计算。
- 缺日期时先澄清；可显式选择带具体日期的“使用当前图表范围”，问题或图表变化后撤销旧确认。
- 可选本地 Ollama 查询计划适配器；默认规则模式，界面显示实际解析方式。

界面配色统一为黑、白、蓝、灰：白色卡片、灰色分隔、黑色正文与蓝色操作；浓度图使用蓝色深浅，相关矩阵使用灰—白—蓝区分负相关、零与正相关，保留数值、缺失符号和图例。历史实验截图保留当时样式。

2026-12-07 已补齐写作前实验：32 个原规则回归案例、24 个扩展诊断案例、36 组 CSV 独立聚合核对、150 个 SciPy 相关系数核对及 17 项 DOM/渲染检查通过。[写作前核查与实验结果](docs/pre-paper-audit.md)；[12 月 5 日初版验证记录](docs/local-test-report.md)。已用 Egolite 完成原 16 项真实浏览器检查及日期澄清补充验收，见 [浏览器报告](docs/browser-validation.md)和[修复报告](docs/date-scope-fix.md)。真实模型初测有效任务 24/24、边界 7/8；日期澄清修复后同集复测有效任务仍为 24/24、边界 8/8，原失败与两份结果并存。窄屏待补；真人使用实验本轮不开展。

## 论文初稿与模型配置

[正式结构论文初稿](paper/manuscript.md)已写入方法、数据实验、真实模型评测、失败讨论和浏览器截图；未验收的窄屏部分保持空白，封面个人信息与完整 AI 交流记录待补。当前为 Markdown 写作稿，最终 Word/PDF 排版待完成。

根目录 `.env` 已创建并被 Git 忽略；公开模板为 `.env.example`。填写：

```dotenv
LLM_API_BASE_URL=
LLM_API_KEY=
LLM_MODEL=
```

兼容 Chat Completions API 的基地址通常填写到 `/v1`；也支持完整 `/chat/completions` 端点。模型名称填写服务商的模型 ID。启动时自动加载 `.env`，已有进程环境变量优先；修改配置后重启服务。配置不完整时显示说明，不会把规则结果冒充模型结果。密钥仅由后端用于请求头，不返回浏览器或写入公开记录。

```bash
python3 -m src.server
# 配置完成后，显式运行真实 API 评测：
python3 -m evaluation.model_evaluation --api
```

真实 API 评测原始记录默认保存在本地被忽略的 `data/evidence/`。服务报告模型名称为 `gpt-6.2-sol`；初测正式调用 29 次，此前有 1 次连通性调用；日期修复同集复测调用 27 次，另有 2 次浏览器 API 请求，其中 1 次成功、1 次服务失败。初测见 [model-evaluation.json](evaluation/paper-results/model-evaluation.json)，修复复测见 [model-evaluation-date-fix.json](evaluation/paper-results/model-evaluation-date-fix.json)。独立参考和重跑复核无需再次调用 API。离线 UI 验收可用 `python3 -m src.server --no-env` 跳过加载配置文件。

日期澄清修复时 41 项 Python 测试全部通过且无跳过，记录见 [unit-results.json](evaluation/unit-results.json)，验证编号 `DATE-SCOPE-20261207-01`；原模型初测编号为 `LLM-REAL-20261207-01`。部署适配新增 6 项测试后共 47 项通过，无状态模式的 17 项前端检查与隔离生产构建也通过，见[部署准备验证](evaluation/deployment-results.json)。

## 本地启动

Vercel 已发布，配置与公开规则模式说明见[部署文档](docs/deployment.md)。10 项匿名公网检查及 Egolite 实际查询/重跑通过；本机 `.env` 不上传，真实模型实验与公开演示分别记录。

本次环境：macOS、Python 3.9.6、Node.js 26.7.0、npm 12.0.2。Python 服务和数据处理均使用标准库。前端图表依赖 Apache ECharts 6.0.0；开发测试依赖 JSDOM 31.0.1，版本锁定在 `package-lock.json`。JSDOM 需要 Node 22.22.2+、24.15+ 或 26+ 中符合其 engines 声明的版本。

从仓库根目录执行：

```bash
npm ci --ignore-scripts
python3 scripts/audit_dataset.py --download
python3 -m src.server
```

首次启动自动把本地归档导入 SQLite。服务打印：

```text
Local: http://127.0.0.1:8765
```

在浏览器打开该地址。使用 `Ctrl+C` 停止服务；端口被占用时运行 `python3 -m src.server --port 8766`。图表脚本由本机提供，安装依赖及下载数据后，默认功能不需要互联网。

## 测试与复现

```bash
# 后端统计、真实 CSV 独立参考、完整四年查询及 HTTP 接口
python3 -m unittest discover -s tests -v

# 固定 24 个有效问题及 8 个边界问题，重建 evaluation/results.json
python3 -m evaluation.run

# 在另一个终端先启动 python3 -m src.server，再运行前端 DOM/渲染检查
npm run test:ui
```

Python 测试在独立临时目录保存证据，HTTP 测试自动使用空闲端口。真实数据测试需要先完成数据导入；缺少数据时会标为跳过，因此验收应确认没有跳过项。前端检查使用模拟 DOM、真实 ECharts SVG 渲染器和本地 HTTP 服务，通过事件接口验证联动，不能替代真实鼠标、布局和浏览器兼容性检查。测试结果见 `evaluation/`。

## 分析口径

- 原始数据不插补。非法数字、负污染物/降水/风速及非正气压标记并排除，原始 ZIP 保留。导入日志见 [data-quality-report.json](docs/data-quality-report.json)。本次未发现需排除的非法数值。
- 日均默认至少 18 个有效小时；可切换 16、20、24 小时。这个门槛是项目分析设定。
- 默认只比较所选站点共同有效日期。切换“各站可用日期”后，每站样本数可能不同。
- 主指标为纳入的站点日均值等权平均。证据面板另列原始有效小时加权均值，两者口径不同。
- 箱线图使用纳入的日均值、线性插值分位数和 1.5×IQR 须线，高值不自动删除。
- 气象关联基于站点日均值，逐对核验样本数，计算处理并列值的 Spearman 相关（排名输入保留小数后 10 位，原日均值不变）。散点显示完整日均点集。
- 热力图使用整个数据集对应污染物的有效最大值固定色阶；缺测或未达到门槛的日期用 × 表示。
- 原始记录入口显示所选日期和站点的全部小时行，包含未纳入日均计算的观测；文件名与 CSV 行号可定位原始来源。
- 时间保留来源钟面值，界面分析采用 Asia/Shanghai 的明确假设，无 UTC 换算。数据描述的是 2013—2017 年历史观测。

## 问答示例

```text
比较2016年1月奥体中心和昌平的PM2.5日均值
2016年1月所有站点PM2.5均值排名
2016年1月所有站点PM2.5均值最低
当前范围PM2.5与风速的相关性
2016-01-01至2016-01-07昌平O3平均值
```

规则入口覆盖这里说明的句式；缺少日期/污染物时提示补充，日期范围外、预测和因果问题返回说明。规则与模型模式均在缺日期时先停止查询，用户可补充日期，或点击显示实际日期的“使用当前图表范围”。明确日期优先，非法日期不会退回默认范围；问题或图表变化后旧确认失效。问答结果不会自动覆盖图表，点击“应用到图表”后才同步。可以下载证据或根据快照重跑统计。[实现与复测](docs/date-scope-fix.md)保留一次额外浏览器 API 服务失败，未将其计作成功。

如本机已经安装 Ollama 并准备好模型，可按 [Ollama 官方接口说明](https://docs.ollama.com/api/chat)启动服务，然后设置已有模型名：

```bash
OLLAMA_MODEL=你的本地模型名 python3 -m src.server
```

Ollama 模式访问本机 `127.0.0.1:11434/api/chat`；配置完整 `.env` 时优先使用兼容 API。两种模式均发送问题、字段说明和当前查询条件，要求返回 JSON；所有计划再经过同一白名单校验。模型不生成可执行代码或 SQL，数字答案由程序计算。真实 API 效果与适配器模拟测试分开记录，见 [评测报告](docs/model-evaluation.md)。

## 论文前补充实验（2026-12-07）

数据字典、逐月缺失、最长缺测段、门槛/日期对齐敏感性、高低七日窗口、分月/季节关联及本机耗时均已运行并保存。见 [写作前核查](docs/pre-paper-audit.md)、[数据字典](docs/data-dictionary.md) 和 [5 组论文分析图](paper/figures/README.md)。科学图为离线分析产物，真实浏览器截图另见 [验收报告](docs/browser-validation.md)。

```bash
# 可选科学分析环境，主服务不需要这些 Python 依赖
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-analysis-lock.txt
.venv/bin/python -m evaluation.paper_experiments
.venv/bin/python -m evaluation.plot_paper_results
python3 -m evaluation.query_stress
```

扩展诊断曾在原版解析器上得到 14/24，修复单日/范围解析与未知条件省略后为 24/24；它是用于修复的回归集，不是独立盲测。Spearman 排名输入统一到小数点后 10 位以处理浮点并列值，原始日均值保持原精度。

真实模型环境预检：`python3 -m evaluation.model_evaluation --check`。已有本地模型时使用 `--model 模型名称` 运行评测，原始提示与回答默认写入被 Git 忽略的 `data/evidence/`。模型网络错误、无效 JSON 及澄清原因需人工核对；未运行模型时不报告模型准确率。[真人使用实验协议](evaluation/user-study-protocol.md)作为未来工作草案保存，本轮按用户要求不开展。

## 文件组织

- `src/data.py`：带来源行号、缺失/无效日志的 SQLite 导入。
- `src/analytics.py`：口径校验、聚合、分布、相关与证据快照。
- `src/query.py`：规则查询、本地模型适配、确定性文字答案。
- `src/server.py`：绑定回环地址的 HTTP 服务与导出接口。
- `web/`：中文界面、状态联动和本地 ECharts 图表。
- `tests/`：统计、数据、HTTP 与 DOM 集成测试。
- `evaluation/`：固定查询案例与实际运行结果。
- [研究方案](docs/research-proposal.md)、[课件索引](docs/course-materials.md)、[数据核验](docs/data-audit.json)、[本地测试报告](docs/local-test-report.md)。

`data/raw/`、`data/processed/`、`data/evidence/` 默认不提交。证据编号由数据指纹、统计代码指纹与规范化计划生成；同版本可重算核验。数据或统计代码变化时，旧快照会提示版本不匹配。本机服务绑定回环地址；Vercel 入口另以公开只读规则模式运行，并使用计划与结果指纹支持无状态重跑，发布状态见[部署文档](docs/deployment.md)。

## 数据与论文

Chen, S. (2017). *Beijing Multi-Site Air Quality*. UCI Machine Learning Repository. [DOI: 10.24432/C5RK5G](https://doi.org/10.24432/C5RK5G)，CC BY 4.0。发布衍生数据时保留署名、来源及修改说明。代码与文档尚未指定独立开源许可证。

正式结构论文 Markdown 初稿已完成，PDF 排版待完成；课程材料注明提交截止为 2026-12-09 23:59（北京时间）。课件原件、个人学号、密钥及参与者个人信息不放入公开仓库。
