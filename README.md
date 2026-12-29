# Stress–Strain Studio · 应力–应变曲线工作台

当前应用版本见 [VERSION](VERSION)，历次变化见 [更新日志](CHANGELOG.md)。从 [Releases](https://github.com/Biansjk/stress_strain_studio/releases) 下载带标签的源码。

对齐分别采集的准静态压缩应力和光学引伸计应变数据，支持多标距融合、滤波、曲线拟合、力学指标提取与导出。

## 本地运行

推荐 Python 3.11。在项目根目录运行以下命令。

~~~sh
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# macOS / Linux 请改用 source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
~~~

默认打开 http://127.0.0.1:8765 。如端口被占用，请以终端输出为准。服务仅供本机使用，按 Ctrl+C 停止。

## 首次分析

仓库不附实验数据。导入文件由本地服务处理，数据和结果保存在 data/ 与 output/，均已排除在版本管理之外。

1. 点击「导入数据」，分别选择试验机导出的应力数据和对应的应变工作簿。
2. 应力文件支持 CSV 或 Excel。应变数据每个样品使用一个工作簿，文件名与样品编号对应，每个工作表表示一个标距。
3. 核对单位、试样截面尺寸、起载位置及各标距的有效区间。检查原始和处理后曲线，再导出结果。

不同设备的表头和通道排列可能不同。解析规则见 backend/engine/parsers.py，预设分组可在 backend/config.py 的 DEFAULT_GROUPS 中维护。

## 测试和许可

运行 python -m pytest -q 检查首页、API 和数值序列化。测试无需实验文件。

项目代码采用 [MIT](LICENSE) 许可。随附的 Apache ECharts 5.5.0 保留其[许可证](frontend/vendor/LICENSE)与[版权声明](frontend/vendor/NOTICE)。
