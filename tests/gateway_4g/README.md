# 4G 网关自动化测试

用 pytest 运行。首次建议先监听广播，确认能收到数据，再测试设备连接。**不要直接运行整个目录**，其中有写参数、重启和固件升级用例。

## 1. 准备环境

在项目根目录（有 `pytest.ini` 的目录）打开 PowerShell。已有虚拟环境可跳过第一行。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

1. 给网关上电，确认网关已联网，附近有正在发送蓝牙广播的设备。
2. 核对公共配置 `config/config.ini` 的 `[mqtt]`，确认电脑能访问对应服务器，账号有测试主题的订阅权限。连接等下发操作还需要发布权限。
3. 打开 [broadcast.yaml](../../config/gateway_4g/broadcast.yaml)，将 `gateway.usbmac` 和 `gateway.broadcast_topic` 末尾的 MAC 同时换成实测网关的 MAC。使用 12 位十六进制字符，不带冒号。主题不会自动跟随 MAC 更新。

## 2. 先确认能收到广播

```powershell
.\.venv\Scripts\python.exe -m pytest -v -s tests/gateway_4g/test_4g_broadcast_count.py
```

订阅确认最多等 10 秒，随后按 `broadcast.count_listen_duration` 监听，当前为 300 秒。查看日志中的收包数和单包设备数量分布。**这个用例只做数量统计，看到 PASSED 也要确认收到了有效广播。**

如果订阅失败，先查 MQTT 地址、账号和主题权限。如果订阅成功但一直是 0 包，核对主题末尾的网关 MAC、网关在线状态和附近设备的广播状态。

## 3. 按需运行其他用例

例如测试连接和断开，先在 [connect.yaml](../../config/gateway_4g/connect.yaml) 中核对 `gateway.usbmac` 和三个主题末尾的网关 MAC，再将 `device.mac` 设为目标蓝牙设备的 MAC，确认设备类型和 UUID 匹配。

```powershell
.\.venv\Scripts\python.exe -m pytest -v -s tests/gateway_4g/test_connect.py
```

其他测试替换命令末尾的文件名即可。配置均在 [config/gateway_4g](../../config/gateway_4g/) 下。只跑某一项时可在文件名后加用例名，例如 `test_parameters.py::test_get_parameters` 只查询参数。

| 测试内容 | 测试文件 | 需要核对的 YAML |
| --- | --- | --- |
| 广播间隔 | `test_4g_broadcast.py` | broadcast |
| 广播性能 | `test_broadcast_performance.py` | broadcast、broadcast_performance |
| 连接距离 | `test_connect_distance.py` | connect、connect_distance |
| 睡眠数据同步 | `test_datasync.py` | connect、datasync |
| 参数读写 | `test_parameters.py` | broadcast、parameters |
| 网关重启 | `test_reboot.py` | broadcast、reboot |
| 重启后参数保持 | `test_persistence.py` | broadcast、parameters、reboot、persistence |
| GATT 采集或 SC02 升级 | `test_gatt.py` | gatt、connect 或 ota |
| 固件升级 | `test_4g_ota.py` | ota |
| SM02 升级中断恢复、断电测试 | `test_sm02_ota_recovery.py`、`test_sm02_ota_power_cycle.py` | sm02_ota_recovery、ota、reboot、broadcast |

- **广播间隔**目前配置为监听 100 秒、目标每秒 1 包、至少 270 包。正常约收到 100 包，也会因包数不足失败。若按配置注释中的 300 秒方案验收，运行前将 `broadcast.timing.listen_duration` 设为 300 秒。
- **升级和断电测试**前确认目标 MAC、启用开关、固件版本和供电安排，使用允许中断的测试设备。

## 4. 查看结果

- 终端中 `PASSED` 表示通过，`FAILED` 表示失败，`ERROR` 表示执行出错，`SKIPPED` 表示跳过。加 `-rs` 可查看跳过原因。
- 详细日志在 `logs/年-月-日/`。Allure 报告生成成功后，打开 `reports/allure-report/<本次运行目录>/index.html`。
- 需要手动核对 MQTT 主题、指令或回执时，参见 [4G 网关 MQTT 手动验证手册](../../config/gateway_4g/文档/4G网关MQTT手动验证手册.md)。
