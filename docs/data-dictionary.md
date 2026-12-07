# 数据字典与统计口径

来源：[UCI Beijing Multi-Site Air Quality](https://archive.ics.uci.edu/dataset/501/beijingmultisiteairqualitydata)，DOI `10.24432/C5RK5G`，CC BY 4.0。以下字段及单位按来源字典记录。原始 ZIP 保留，SQLite 用于查询；导入实现见 `src/data.py`。

| 原始字段 | 本地字段 | 含义与单位 | 处理 |
| --- | --- | --- | --- |
| No | 原始 CSV 中保留 | 文件内记录编号 | 用 `source_file` 与 `source_line` 回查原始行，不作为测量值 |
| year / month / day / hour | timestamp / day | 原始观测年、月、日、小时 | 合并为日期和时间字符串；按 Asia/Shanghai 钟面值假设分析，无 UTC 换算 |
| station | station | 站点名称 | 分组键，与 timestamp 组成唯一键 |
| PM2.5 | pm25 | PM2.5 浓度，μg/m³ | NA/空白为空，负值及非有限数值无效 |
| PM10 | pm10 | PM10 浓度，μg/m³ | 同上 |
| SO2 | so2 | 二氧化硫浓度，μg/m³ | 同上 |
| NO2 | no2 | 二氧化氮浓度，μg/m³ | 同上 |
| CO | co | 一氧化碳浓度，μg/m³ | 按本来源单位，不转换为其他数据源常用单位 |
| O3 | o3 | 臭氧浓度，μg/m³ | 同其他污染物 |
| TEMP | temp | 温度，°C | NA/空白为空，非有限值无效，负温度保留 |
| PRES | pres | 气压，hPa | NA/空白为空，非有限值及非正值无效 |
| DEWP | dewp | 露点温度，°C | 同 TEMP |
| RAIN | rain | 降水，mm | 缺失为空，负值无效，零保留 |
| wd | wd | 风向类别 | NA/空白为空；不编码为连续数值计算相关 |
| WSPM | wspm | 风速，m/s | 缺失为空，负值无效，零保留 |
| 派生 | source_file / source_line | 原始 CSV 路径与含表头的行号 | 用于定位观测来源 |

站点原始名称为：Aotizhongxin、Changping、Dingling、Dongsi、Guanyuan、Gucheng、Huairou、Nongzhanguan、Shunyi、Tiantan、Wanliu、Wanshouxigong。界面使用中文阅读标签，查询与证据快照仍保留原始英文站点键。

## 聚合与派生特征

- 站点日均：该站当天该字段的有效小时数达到门槛后，计算有效观测的算术平均。默认门槛 18，可比较 16、20；这是项目配置。
- 共同有效日期：每个所选站点都满足污染物门槛的日期；各站比较使用同一日期集合。
- 各站可用日期：各站独立达到门槛即可纳入，站点间日期集合可能不同。
- 总体均值：对纳入的站点日均值等权平均，不称为全市人口加权暴露水平。
- 小时加权均值：所选范围全部有效小时观测的和除以有效小时数，包含未达到日均门槛日期中的有效小时。它与总体均值使用不同分母。
- 分布：日均值按 `(n−1)×p` 位置进行线性插值分位数计算；须线为 1.5×IQR 内最远观测。高值不自动删除。
- 相关：每个变量先独立满足有效小时门槛，再按站点与日期配对。排名输入统一到小数点后 10 位，避免浮点误差拆分并列值；图表和证据中的原始日均值保持原精度。
- 分层特征：年月、季节（DJF/MAM/JJA/SON），用于复查 pooled 相关与分月、分季结果。报告样本数，不计算独立观测假设下的显著性结论。
- 高低窗口：在默认 PM2.5 共同有效日期序列中，枚举无缺口的连续 7 天，选最大均值窗口及与之不重叠的最小均值窗口；并列时选较早起点。全部候选评分随实验输出保存。

缺失值不插补。数值无效项保存质量原因与原始值；全部原始内容保留在 ZIP。当前归档中的非法数值计数为 0，详细缺失统计见 `docs/data-audit.json` 和 `evaluation/paper-results/monthly-missing.csv`。
