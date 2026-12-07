# 论文分析图与图注

生成命令：`.venv/bin/python -m evaluation.plot_paper_results`。每图提供 240 dpi PNG 与 SVG。图源均为本项目真实数据计算，数据来源为 Chen, S. (2017), UCI Beijing Multi-Site Air Quality，CC BY 4.0，DOI `10.24432/C5RK5G`。图中英文用于保证跨机器字体一致，中文说明如下；正式论文可按模板编号。

| 文件 | 建议中文图注 | 统计范围与说明 |
| --- | --- | --- |
| `missingness.png / .svg` | PM2.5 逐站逐月缺失分布 | 12 站点、48 个月，缺失小时数 / 该月原始小时数，色阶固定 0—100% |
| `sensitivity.png / .svg` | 日均有效小时门槛与日期对齐方式的敏感性 | 全期 PM2.5，16/18/20 小时；共同有效日期与各站可用日期，分别显示均值和纳入站点日数 |
| `event-windows.png / .svg` | 固定规则选取的高值与低值连续七日窗口 | 18 小时门槛、12 站点共同日期；淡线为站点，粗线为等权均值，两面板使用相同纵轴 |
| `monthly-correlation.png / .svg` | PM2.5 与风速的逐月关联及全期系数对照 | 站点日均值，逐对满足 18 小时，Spearman ρ，排名精度统一为小数后 10 位；无显著性或因果推断 |
| `backend-latency.png / .svg` | 不同时间范围的本机后端耗时 | 日、月、年、四年；每项预热一次后重复 20 次，计算＋JSON 序列化；不含浏览器与模型 |

这些是离线实验分析图，不能标注为真实浏览器运行截图。数据与算法版本及每张图的指纹见 `manifest.json`，表中图注应与 `docs/pre-paper-audit.md` 的实际结果配套使用。
