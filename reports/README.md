# 公共 Allure 测试报告

按原命令运行选定的 pytest 用例。结束后终端显示 Allure HTML 路径，双击 `reports/allure-report/批次号/index.html` 即可查看。每次生成独立文件，不需要执行脚本或启动服务。

结果数据保存在 `reports/allure-results/批次号`。报告按产品目录和模块分组，日志附件受 pytest 捕获设置影响。报告可能含设备信息、参数和日志，分享前检查并脱敏。

## 新电脑首次安装

准备 Java 17、Node.js 和项目虚拟环境。在项目根目录执行以下命令。npm 只用于安装项目内的 Allure 2 工具，测试时无需联网安装。

```powershell
python -m pip install -r requirements.txt
npm.cmd ci --prefix reports/tools --ignore-scripts
```

将 pytest.ini 的 product_allure_dir 留空可关闭自动报告。显式指定 --alluredir 时只采集原始结果，由调用方管理 HTML。仅收集用例或没有结果时不会生成报告。历史批次可选用 open.ps1 查看。
