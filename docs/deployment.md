# Vercel 部署

当前状态：2026-12-09 已发布到 Vercel Production，公开地址为 **[https://computer-visual.vercel.app/](https://computer-visual.vercel.app/)**。首次发布源码版本为 `9d2417a37b444c9679a255c0661ad6d210df9ae0`，源仓库继续使用 [Computer-visual](https://github.com/18964154265/Computer-visual)。

验证编号：`VERCEL-LIVE-20261209-01`。10 项匿名公网检查通过，Egolite 中实际操作日期澄清、确认查询、证据面板和重跑也通过，见[线上验证记录](../evaluation/production-validation.json)。另有发布前 47 项 Python 测试、无状态模式下 17 项 DOM/渲染检查及隔离生产构建记录。

## 部署方式

Vercel 导入该 GitHub 仓库，根目录保持仓库根目录，Framework Preset 使用 Other。`vercel.json` 提供安装、构建和输出目录，无需填写环境变量。

- 安装：`npm ci --omit=dev --ignore-scripts`，只安装公开图表运行依赖。
- 构建：`python3 scripts/build_vercel.py`，从官方来源下载原始归档，校验固定 SHA-256 后重建完整 SQLite。
- 静态输出：`public/`，包含页面、脚本、样式、ECharts 及许可、公开数据版本清单。
- 后端：`api/index.py`，Python 3.12，读取打包数据库，复用原统计内核；函数不写仓库目录。
- 路由：`/api/*` 转发至同一个 Python 函数，并保留规范化接口路径。

GitHub Pages 适合静态资源，当前项目的 Python 查询、原始记录与证据接口由 Vercel Functions 运行。[Python 运行时](https://vercel.com/docs/functions/runtimes/python)支持标准 HTTP handler；函数打包与请求响应限制见[官方限制](https://vercel.com/docs/functions/limitations)。构建生成的数据库不提交 Git；`.vercelignore` 排除本机密钥、私有调用记录、论文与临时文件，函数打包也显式排除无关文件。

## 公开版本的功能

保留完整历史数据、筛选联动、五种图表、原始记录分页、规则问答、日期澄清与显式范围确认、证据 JSON/CSV 下载及重跑。界面如实显示“规则解析（公开演示）”。线上入口不会加载本机 `.env`，即使平台误配模型环境变量，也不会调用付费模型。本机模型配置与原真实模型评测保持独立。

无状态函数之间不共享本地证据文件，因此公开版本返回完整结果指纹 `result_sha256`。证据面板提交原计划、数据/计算版本、证据编号和原结果指纹，服务器重新计算完整结果并比对指纹；不是把新结果与自身比较。CSV 下载携带原计划并检查证据编号与当前版本是否匹配。下载的 JSON 可保留原结果与指纹；单独编号不承担云端长期存储功能。

API 查询是公开只读查询。跨站浏览器 Origin 检查保留，本机服务默认的回环主机限制保持不变。此部署不引入数据库写入、账户注册或参与者资料收集。

## 复现与检查

```bash
npm ci --ignore-scripts
python3 scripts/build_vercel.py
python3 -m unittest discover -s tests -v
```

本机服务仍使用 `python3 -m src.server`。需要本地模拟无状态函数时，可用 `ThreadingHTTPServer` 加载 `api.index.handler`；它使用公开规则模式，与线上入口一致。

本地检查覆盖外部 Host 与同源限制、不调用模型、不写证据文件、跨实例重跑、修改结果指纹/版本/计划时的拒绝或不一致、跨实例 CSV 导出、日期澄清和路由重写。线上检查已确认首页/元数据匿名访问、完整数据范围、日期澄清与确认、证据重跑及篡改检测、CSV 导出、来源行号分页，以及完整四年查询与本地计算在 10⁻⁹ 容差内一致。`/data-manifest.json` 公开标识实际构建的数据与代码版本。

本地准备记录见 [deployment-results.json](../evaluation/deployment-results.json)：隔离目录仅复制部署源码与锁文件，不复制 `.env`、原始数据或现有数据库，实际下载官方归档并从零构建成功。六污染物在完整四年、16 小时门槛、各站可用日期下的完整 JSON 响应约 3.13—3.16 MB，低于当前普通函数响应上限；具体字节数保留在验证记录中。该文件保留发布前准备状态，实际发布及公网结果另见 `production-validation.json`。
