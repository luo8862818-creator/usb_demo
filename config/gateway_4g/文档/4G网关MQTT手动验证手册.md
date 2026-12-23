# 4G 网关 MQTT 手动验证手册

适用于本项目 gateway_4g 测试环境。在 MQTT 客户端先订阅，再单次发布，最后用同一任务的回执和实际数据交叉检查。各节的 JSON 是独立示例，不要整份批量发送。

**快速定位**　1.1 模拟广播 · 2.4 床垫错误 UUID · 4.2 参数备选值 · 4.4 持久化 · 6.5 标签错误 UUID · 6.6 多设备 OTA · 第 8 节真实回执（只读）

## 1. 主题速查

使用 [gateway_mqtt.bat](gateway_mqtt.bat) 可独立订阅和单次发布，默认订阅 `VS/UPLINK/GE/#`。操作见文末第 9 节。

| 要验证的功能 | 先订阅（上行） | 再发布（下行） |
|---|---|---|
| 真实广播、广播计数 | `VS/UPLINK/GE/BROADCAST/4851EFFFFFFF` | 无需下发 |
| 广播性能压测（模拟回环） | `VS/UPLINK/GE/BROADCAST/4851EFFFFFFF` | 同一上行主题，QoS 0，见 1.1 |
| 连接、停止、测距、GATT 波形 | `VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF` 和 `VS/UPLINK/GE/CONNECT/DATA/4851EFFFFFFF` | `VS/DOWNLINK/GE/CONNECT/4851EFFFFFFF` |
| 睡眠记录同步 | `VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF` 和 `VS/UPLINK/GE/CONNECT/SYNC/DATA/4851EFFFFFFF` | `VS/DOWNLINK/GE/CONNECT/4851EFFFFFFF` |
| 配置查询、修改、回读 | `VS/UPLINK/GE/CONFIG/RSP/4851EFFFFFFF` | `VS/DOWNLINK/GE/CONFIG/4851EFFFFFFF` |
| 重启、恢复出厂 | `VS/UPLINK/GE/REBOOT/RSP/4851EFFFFFFF` 和广播 | `VS/DOWNLINK/GE/REBOOT/4851EFFFFFFF` |
| SM02、SC02、GE 升级 | `VS/UPLINK/GE/OTA/RSP/4851EFFFFFFF`，GE 另订阅广播 | `VS/DOWNLINK/GE/OTA/4851EFFFFFFF` |

**一次订阅全部测试主题**（每行是一条独立订阅，可只选需要的主题）

```text
VS/UPLINK/GE/BROADCAST/4851EFFFFFFF
VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF
VS/UPLINK/GE/CONNECT/DATA/4851EFFFFFFF
VS/UPLINK/GE/CONNECT/SYNC/DATA/4851EFFFFFFF
VS/UPLINK/GE/CONFIG/RSP/4851EFFFFFFF
VS/UPLINK/GE/REBOOT/RSP/4851EFFFFFFF
VS/UPLINK/GE/OTA/RSP/4851EFFFFFFF
```

### 发送前核对

- 使用与测试环境相同的 Broker、独立 Client ID。订阅 QoS 0，网关指令发布 QoS 1，模拟广播发布 QoS 0，Retain 关闭，正文用 UTF-8 JSON。不要启用定时循环发布。避免与 pytest 同时操作同一设备。
- 网关 `4851EFFFFFFF`，床垫 SM02 `C4D106FFFF15`，标签 SC02 `4852FF000012`。换网关时同步替换主题末尾和报文中的 `usbmac`。换设备时修改 `mac`，OTA 的 MAC 在 `device` 数组内。回包 MAC 可能小写并带冒号。
- 每个新任务换一个 UUID 格式的 `taskId`。**同一轮启动和停止共用 taskId**，还要核对 `action`。示例值固定，重复验证时要更新。保存发送前后的原始报文和时间，避免误认旧消息。
- 第一次可先看广播、再发第 4 节的 `get` 校验上下行。客户端发布成功只说明消息已提交。设备侧还要核对对应回执和实际行为。以下超时与阈值来自项目配置，手动发送不会触发脚本的自动清理与恢复。

### 1.1 广播性能压测 · 模拟上行回环

**只看真实广播时不要发布本节报文。** 性能用例会向广播上行主题写入模拟数据，其他订阅者也会收到。请在隔离的测试环境操作，不要与真实广播计数或过滤验证混跑。

先订阅、再向同一主题单次发布，订阅和发布均用 QoS 0，Retain 关闭。

```text
VS/UPLINK/GE/BROADCAST/4851EFFFFFFF
```

**模拟发送示例**。以下是一台设备的最小回环样本，使用当前配置第一条 adv 和生成规则，rssi 为字符串。无 taskId，不等待 RSP。

```json
{
  "usbmac": "4851EFFFFFFF",
  "device": [
    {
      "mac": "c4:d1:fe:ed:00:01",
      "rssi": "-65",
      "adv": "02010605095253303114FF56530002D8CDCD4BA98FDD43008C9B0040114F"
    }
  ]
}
```

在订阅端按 usbmac 和模拟 MAC 核对回环内容。当前 [压测配置](../broadcast_performance.yaml) 是 200 台、每批 20 台、每秒 3 轮、持续 600 秒，RSSI 在 -80 至 -55 间随机变化。单次手发只能核对报文和回环，不能替代压测或证明蓝牙扫描、白名单过滤生效。

## 2. SM02 连接、原始波形与停止

先订阅：

```text
VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF
VS/UPLINK/GE/CONNECT/DATA/4851EFFFFFFF
```

启动和停止都发到：

```text
VS/DOWNLINK/GE/CONNECT/4851EFFFFFFF
```

### 2.1 启动采集 bcgstart

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0001",
  "type": "cmd",
  "data": {
    "action": "bcgstart",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008307",
    "write_uuid": "b75c49d204a34071a0b5358502008307",
    "notify_uuid": "b75c49d204a34071a0b5358503008307"
  }
}
```

1. 在 CONNECT/RSP 等待最多 120 秒。匹配 `taskId`、`action=bcgstart`、`result=1`。部分回执的 action、result 在 data 内。
2. 从下发时刻开始保留 CONNECT/DATA。按 `usbmac` 和 `device[].mac` 筛选，查看对应 `data` 十六进制串。波形可能早于回执到达。
3. 正常对照检查连续 3 包，每包 10 帧，每帧 22 字节，每帧头 `0614`。每包 220 字节即 440 个十六进制字符。相邻两包的 MQTT 接收间隔应在 9.5～10.5 秒之间。记录每包时间，便于区分结构错误和间隔异常。

### 2.2 停止采集 bcgstop

复制本轮启动报文，仅把 `data.action` 改成 `bcgstop`。下例与 2.1 配对。即使启动超时也尝试清理，未确认停止前不要叠加新连接。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0001",
  "type": "cmd",
  "data": {
    "action": "bcgstop",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008307",
    "write_uuid": "b75c49d204a34071a0b5358502008307",
    "notify_uuid": "b75c49d204a34071a0b5358503008307"
  }
}
```

15 秒内等待同一 taskId 的 `bcgstop` 成功回执，再监听 10 秒，目标设备应不再上报波形。

### 2.3 手动复核错误 UUID

先完成一次正确采集和停止。每轮只把 2.1 中的一项替换成下表错误值，其他参数保持原值，换新 taskId。停止时沿用本轮参数。每次反例后恢复正确配置，再完整执行 2.1～2.2。

| 字段 | 正确值 | 错误示例 |
|---|---|---|
| service_uuid | `b75c49d204a34071a0b5358501008307` | `b75c49d204a34071a0b5358501008300` |
| write_uuid | `b75c49d204a34071a0b5358502008307` | `b75c49d204a34071a0b5358502008300` |
| notify_uuid | `b75c49d204a34071a0b5358503008307` | `b75c49d204a34071a0b5358503008300` |

- 回执为 1 时，从回执起完整监听 60 秒，记录首包时间、总包数、有效帧和异常包。回执为 0 时再观察 10.5 秒。两种情况均保留下发后、回执前的数据。
- 错误 UUID 仍收到有效波形时保留证据；未收到数据也要确认正确配置可正常采集。超时、异常格式、对照失败均不能证明错误 UUID 已被拒绝。MQTT 无法单独证明底层写操作使用了哪个特征。
- 测距复用同一组报文。按当前测距配置，每次等待连接 60 秒，超时先发停止，再等 5 秒重试。记录距离和首包时间。

### 2.4 SM02 反例发送区 · 每次选一条

先订阅 `VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF` 和 `VS/UPLINK/GE/CONNECT/DATA/4851EFFFFFFF`。三条都发到：

```text
VS/DOWNLINK/GE/CONNECT/4851EFFFFFFF
```

下面每条只改一个 UUID，均为下发模板。按 2.3 完成 60 秒观察。**停止时复制自己刚发送的反例，只把 bcgstart 换成 bcgstop**，保留该轮 taskId 和错误 UUID。确认释放后再用 2.1 的正确配置和新 taskId 复测。

#### Service UUID 错误 · service_uuid 末位改为 0

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805001001",
  "type": "cmd",
  "data": {
    "action": "bcgstart",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008300",
    "write_uuid": "b75c49d204a34071a0b5358502008307",
    "notify_uuid": "b75c49d204a34071a0b5358503008307"
  }
}
```

#### Write UUID 错误 · write_uuid 末位改为 0

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805001002",
  "type": "cmd",
  "data": {
    "action": "bcgstart",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008307",
    "write_uuid": "b75c49d204a34071a0b5358502008300",
    "notify_uuid": "b75c49d204a34071a0b5358503008307"
  }
}
```

#### Notify UUID 错误 · notify_uuid 末位改为 0

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805001003",
  "type": "cmd",
  "data": {
    "action": "bcgstart",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008307",
    "write_uuid": "b75c49d204a34071a0b5358502008307",
    "notify_uuid": "b75c49d204a34071a0b5358503008300"
  }
}
```

## 3. SM02 睡眠记录同步 datasync

先订阅：

```text
VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF
VS/UPLINK/GE/CONNECT/SYNC/DATA/4851EFFFFFFF
```

下发主题：

```text
VS/DOWNLINK/GE/CONNECT/4851EFFFFFFF
```

**发送前必须替换示例中的三个时间戳**。使用 13 位 Unix 毫秒整数。按项目默认值，`now_timestamp` 和 `end_timestamp` 都填发送时刻，`start_timestamp` 填测试机本地时间前天零点。不要直接发送 YAML 中的 now 或 day_before_yesterday。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0002",
  "type": "cmd",
  "data": {
    "action": "datasync",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008307",
    "write_uuid": "b75c49d204a34071a0b5358502008307",
    "notify_uuid": "b75c49d204a34071a0b5358503008307",
    "now_timestamp": 1797912000000,
    "start_timestamp": 1797696000000,
    "end_timestamp": 1797912000000
  }
}
```

等待 `datasync` 成功回执，再看 SYNC/DATA，默认同步等待 60 秒。检查目标设备、`pkgSeq`、`connResult=1`、`syncDataCnt` 与 `syncData` 列表长度一致，每包最多 10 条。结束包应有 `isEnd=true`、`syncResult="complete"`，本项目要求累计至少 1 条记录。单独结束包允许 0 条。记录 `rtc_error`、`sync_error` 或 `ble_interrupt` 等原始错误。

**同步结束或异常后断开**。仍发到上述 CONNECT 主题，沿用同步的 taskId，去掉三个时间戳。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0002",
  "type": "cmd",
  "data": {
    "action": "bcgstop",
    "usbmac": "4851EFFFFFFF",
    "mac": "C4D106FFFF15",
    "dev_type": 2,
    "uuid_type": 2,
    "service_uuid": "b75c49d204a34071a0b5358501008307",
    "write_uuid": "b75c49d204a34071a0b5358502008307",
    "notify_uuid": "b75c49d204a34071a0b5358503008307"
  }
}
```

## 4. 网关参数查询、修改与持久化

先订阅配置回执和广播：

```text
VS/UPLINK/GE/CONFIG/RSP/4851EFFFFFFF
VS/UPLINK/GE/BROADCAST/4851EFFFFFFF
```

本节所有 get 和 set 都发到：

```text
VS/DOWNLINK/GE/CONFIG/4851EFFFFFFF
```

### 4.1 读取当前配置 get（只读）

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0003",
  "usbmac": "4851EFFFFFFF",
  "action": "get"
}
```

等待 15 秒，按 taskId 匹配 `result=1`。查看 `model`、`version` 和参数原值，部分字段在 `config` 对象内。先保存原值，分享回执前遮盖账号、口令和服务器凭据。

### 4.2 修改单个参数 set

#### 复现 pytest 的选值顺序

先用 get 取得原值。若原值等于首选值，脚本改用备用值；若备用值也与原值相同，跳过该项。下面的完整 JSON 以首选值为例，需测备用值时只替换对应字段值。表内保留 JSON 类型，方括号和双引号也要复制。

| 字段 | 首选值 | 备用值 |
|---|---|---|
| `scan_report_time` | `2` | `1` |
| `filter_rssi` | `90` | `100` |
| `sm02_filter_mask` | `["C4D1"]` | `["C4D1"]` |
| `sc02_filter_mask` | `["4852"]` | `["4852"]` |
| `env_report_interval` | `15` | `10` |
| `env_report_enable` | `0` | `1` |
| `net_log_enable` | `0` | `1` |
| `net_log_level` | `"debug"` | `"debug"` |
| `conn_queue_timeout` | `120` | `180` |
| `auto_reset_time` | `"05"` | `"04"` |
| `auto_reboot_enable` | `1` | `1` |

普通参数测试结束时脚本尝试恢复原值。4.3 的越界值和 4.4 的持久化目标值按各自章节执行，不套用此表。

**以下每个示例都会尝试改写配置，只选择需要的那条。** 每次先 get，再 set，等 `result=1` 且 `failed` 为空，再用新 taskId 发 get 核对实际值，最后检查广播或对应功能。完成后使用同一个字段、原值和新的 taskId 发 set 恢复，再 get 确认。手动操作不会自动恢复。

#### scan_report_time · 广播上报周期改为 2 秒。至少观察两次新广播，原值已为 2 时可改测 1 秒。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0010",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "scan_report_time": 2
}
```

#### filter_rssi · RSSI 过滤阈值。按测试配置填 1～100 的正数，修改后可能看不到较弱信号。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0011",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "filter_rssi": 90
}
```

#### sm02_filter_mask · SM02 白名单。数组内填写 MAC 前缀，最多 10 个；先保存原列表。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0012",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "sm02_filter_mask": [
    "C4D1"
  ]
}
```

#### sc02_filter_mask · SC02 白名单。仅保留示例前缀会影响其他标签的上报。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0013",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "sc02_filter_mask": [
    "4852"
  ]
}
```

#### env_report_interval · 温湿度上报间隔 15 秒。开启上报后观察。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0014",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "env_report_interval": 15
}
```

#### env_report_enable · 温湿度上报开关。0 关闭，1 开启。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0015",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "env_report_enable": 0
}
```

#### net_log_enable · 网络日志上传开关。0 关闭，1 开启。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0016",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "net_log_enable": 0
}
```

#### net_log_level · 日志等级。可选 debug、info、warn、error。当前项目对 debug 兼容回读数字 3。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0017",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "net_log_level": "debug"
}
```

#### conn_queue_timeout · 连接任务超时 120 秒，与 MQTT 客户端等待时间分开设置。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0018",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "conn_queue_timeout": 120
}
```

#### auto_reset_time · 定时重启小时。使用带引号的 00～23；若已启用定时重启，会改变触发时间。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0019",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "auto_reset_time": "05"
}
```

#### auto_reboot_enable · 启用定时重启。发送前确认重启小时；0 关闭，1 开启。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0020",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "auto_reboot_enable": 1
}
```

### 4.3 非法参数测试（故意填写超限值）

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0021",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "filter_rssi": 999
}
```

预期 `result=0`，`failed` 包含 `filter_rssi`。重新 get 核对原值未变，观察广播。若意外写入，按 4.2 恢复原值。

### 4.4 参数持久化与重启验证

**开始前一次订阅以下三条**，重启后如客户端掉线，重新连接并确认订阅仍有效。

```text
VS/UPLINK/GE/CONFIG/RSP/4851EFFFFFFF
VS/UPLINK/GE/REBOOT/RSP/4851EFFFFFFF
VS/UPLINK/GE/BROADCAST/4851EFFFFFFF
```

| 操作顺序 | 下发主题 | 检查点 |
|---|---|---|
| ① get → set → get | `VS/DOWNLINK/GE/CONFIG/4851EFFFFFFF` | 记录原值和写入后的实际值 |
| ② reboot | `VS/DOWNLINK/GE/REBOOT/4851EFFFFFFF` | 等重启回执和新广播 |
| ③ get → 按需 set 恢复 → get | `VS/DOWNLINK/GE/CONFIG/4851EFFFFFFF` | 核对重启后保留的值和恢复结果 |

每个动作换新 taskId。先 get 保存原值，按项目持久化用例设置 `auto_reset_time` 为 `"12"`，原值相同时可跳过。确认回读一致，再按第 5 节普通重启一次，广播恢复后用新任务 get 核对。当前 persistence.yaml 的 `restore_original=false` 会保留修改；手动验证完如需恢复，请另发 set 写回原值。此流程只验证软件重启后的保持情况。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0022",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "auto_reset_time": "12"
}
```

## 5. 网关重启与恢复出厂

先订阅：

```text
VS/UPLINK/GE/REBOOT/RSP/4851EFFFFFFF
VS/UPLINK/GE/BROADCAST/4851EFFFFFFF
```

下发主题：

```text
VS/DOWNLINK/GE/REBOOT/4851EFFFFFFF
```

### 5.1 普通重启 reboot

会中断当前连接。确认没有进行中的采集、同步或升级后，仅发送一次。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0023",
  "usbmac": "4851EFFFFFFF",
  "action": "reboot"
}
```

15 秒内等待 `result=1`。从回执 1.5 秒后开始，最多等 120 秒，检查目标网关有新广播且 `device` 非空。广播恢复只能证明重新收到数据。

### 5.2 恢复出厂 reset_all（清空配置）

**会清空网关配置，可能失去当前 MQTT 连接。普通重启请用 5.1。** 仅在明确要验证恢复出厂、已备份配置并具备重新配网条件时单次下发。不会自动恢复原配置。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0024",
  "usbmac": "4851EFFFFFFF",
  "action": "reset_all"
}
```

15 秒内看回执，项目从回执 2.5 秒后开始检查广播恢复，等待上限 120 秒。若连接配置已改变，先确认网关实际接入的服务器，再核对恢复后的参数。不要因原主题无消息就重复下发。

## 6. OTA 升级（会实际刷写固件）

先订阅 OTA 回执，网关本机升级再订阅广播：

```text
VS/UPLINK/GE/OTA/RSP/4851EFFFFFFF
VS/UPLINK/GE/BROADCAST/4851EFFFFFFF
```

三个目标共用下发主题：

```text
VS/DOWNLINK/GE/OTA/4851EFFFFFFF
```

**每次只发一个任务。** 以下地址来自当前 [ota.yaml](../ota.yaml)，未验证文件可用性。先确认实机型号、MAC、升级前版本和固件适配性。停止现有采集后再升级。手动发布不受 YAML 开关限制，不自动回滚。OTA 报文没有 `action`，下行参数放在顶层。

### 6.1 SM02 床垫 OTA

注意采集报文的 `uuid_type` 是数字 2，床垫升级使用字符串 `"02"`，且三个 UUID 均不同。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0025",
  "usbmac": "4851EFFFFFFF",
  "target": "SM02",
  "device": [
    {
      "mac": "C4D106FFFF15"
    }
  ],
  "uuid_type": "02",
  "service_uuid": "01102ec78a0e7390e111c20860270000",
  "write_uuid": "01002ec78a0e7390e111c20860270000",
  "notify_uuid": "02002ec78a0e7390e111c20860270000",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS-BM0X-01_V1.0.25.bin"
}
```

### 6.2 SC02 标签 OTA

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0026",
  "usbmac": "4851EFFFFFFF",
  "target": "SC02",
  "device": [
    {
      "mac": "4852FF000012"
    }
  ],
  "uuid_type": "01",
  "service_uuid": "FEB3",
  "write_uuid": "FED7",
  "notify_uuid": "FED8",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS_ST04_01_V1.0.24__adv_pack_test.bin"
}
```

**复现 GATT 对照时**，依次只改 `service_uuid` 为 `FEB0`、只改 `write_uuid` 为 `FED0`、只改 `notify_uuid` 为 `FED0`，最后三项都恢复正确值。每轮从上面的原始报文复制，换 taskId。四轮均可能真实刷写。确认上一任务有最终结果，等 10 秒再发下一轮。超时未结束则停止后续下发。

### 6.3 GE 网关本机 OTA

**当前示例允许降级**（`allow_downgrade=true`），会影响整台网关。只有确认需要此版本且允许降级时才使用。目标为 GE，无蓝牙设备列表和特征 UUID。

```json
{
  "taskId": "62bd46c8-11a7-42ec-8f0e-4bb39a6e0027",
  "usbmac": "4851EFFFFFFF",
  "target": "GE",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS_GE03_03_V1.0.0.bin",
  "version": "V1.0.0",
  "allow_downgrade": true
}
```

### 6.4 如何看 OTA 回执

| 观察项 | 手工判断 |
|---|---|
| 任务匹配 | 按 `taskId`、`usbmac`、`target` 区分任务。下载进度可能没有设备 MAC，蓝牙透传和单台结果还要核对 `mac`。 |
| `msgType=progress` | `downloadPercent` 是网关下载进度，`transferPercent` 是蓝牙透传进度，范围 0～100%，不应倒退。下载 100% 本身不能证明设备已经升级。 |
| SM02 / SC02 | 关注透传过程和 `msgType=result`。最终下载与透传均为 100%、`result=1` 表示网关报告成功。实际版本需另行核对。 |
| GATT 专项与普通 OTA 差异 | GATT 允许首次下载进度为 100%，但成功还要有大于 0 的透传进度报文。普通 OTA 用例仍检查下载历史从 0 开始。对比 pytest 时注明运行的是哪一种。 |
| 错误 UUID | 下载完成后明确传输失败、透传 0%、正确对照通过，符合反例预期。下载 0%、无设备 MAC、无透传就终止，属于提前失败，无法确认 UUID 是否生效。 |
| GE | 检查下载和最终结果，无蓝牙透传要求。成功回执后等 2 秒，120 秒内核对广播恢复，再用第 4 节 get 核对 version。 |
| 超时 | 当前每轮上限 300 秒。未收到匹配终态时保留原始消息，不要直接重复升级。 |

### 6.5 SC02 反例发送区 · 可能实际刷写

订阅 `VS/UPLINK/GE/OTA/RSP/4851EFFFFFFF`，三条都发到：

```text
VS/DOWNLINK/GE/OTA/4851EFFFFFFF
```

**每次只选一条，核对标签 MAC 和固件。** 每轮等最终回执，确认任务结束后再间隔 10 秒。超时未结束时停止下发。最后用 6.2 的正确 UUID 和新 taskId 做对照。记录下载、透传与最终结果，判断方法见 6.4。

#### Service UUID 错误 · service_uuid 末位改为 0

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805002001",
  "usbmac": "4851EFFFFFFF",
  "target": "SC02",
  "device": [
    {
      "mac": "4852FF000012"
    }
  ],
  "uuid_type": "01",
  "service_uuid": "FEB0",
  "write_uuid": "FED7",
  "notify_uuid": "FED8",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS_ST04_01_V1.0.24__adv_pack_test.bin"
}
```

#### Write UUID 错误 · write_uuid 末位改为 0

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805002002",
  "usbmac": "4851EFFFFFFF",
  "target": "SC02",
  "device": [
    {
      "mac": "4852FF000012"
    }
  ],
  "uuid_type": "01",
  "service_uuid": "FEB3",
  "write_uuid": "FED0",
  "notify_uuid": "FED8",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS_ST04_01_V1.0.24__adv_pack_test.bin"
}
```

#### Notify UUID 错误 · notify_uuid 末位改为 0

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805002003",
  "usbmac": "4851EFFFFFFF",
  "target": "SC02",
  "device": [
    {
      "mac": "4852FF000012"
    }
  ],
  "uuid_type": "01",
  "service_uuid": "FEB3",
  "write_uuid": "FED7",
  "notify_uuid": "FED0",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS_ST04_01_V1.0.24__adv_pack_test.bin"
}
```

### 6.6 普通 OTA 多设备模板 · 必须替换 MAC

普通 SM02 或 SC02 升级支持同一型号 1～5 台，MAC 去冒号后应为 12 位十六进制且不重复。GATT 专项仍限制单台 SC02。不同型号分开建任务，不混用 UUID 或固件。

先订阅 `VS/UPLINK/GE/OTA/RSP/4851EFFFFFFF`，发布到 `VS/DOWNLINK/GE/OTA/4851EFFFFFFF`。下例使用 SM02，**两个占位符都换成核对过的床垫 MAC 后再发**，同批设备共用一个 taskId。要升级多台 SC02，用 6.2 的完整报文，仅将 device 换成多台标签的数组并更新 taskId。

```json
{
  "taskId": "ef9abc58-1c42-4aa6-9354-b53805003001",
  "usbmac": "4851EFFFFFFF",
  "target": "SM02",
  "device": [
    {
      "mac": "替换为第一台SM02的MAC"
    },
    {
      "mac": "替换为第二台SM02的MAC"
    }
  ],
  "uuid_type": "02",
  "service_uuid": "01102ec78a0e7390e111c20860270000",
  "write_uuid": "01002ec78a0e7390e111c20860270000",
  "notify_uuid": "02002ec78a0e7390e111c20860270000",
  "url": "http://120.24.27.76:8895/sleeping-bag/version/download/VS-GE03-03/VS-BM0X-01_V1.0.25.bin"
}
```

先核对同一 taskId 的共享下载进度，再按 mac 分别记录每台透传进度和 result。第一台成功时不能结束整批判断。目标列表中每个 MAC 都收到成功终态才算整批成功。缺少 MAC 的整批失败单独记录，未收到终态的设备标为未确认。

## 7. 手动验证与 pytest 对照记录

每轮单独留一份记录，先按 taskId 查回执，再按 MAC 和时间定位数据。没有 taskId 的波形包不能只凭时间归属到某台设备。

```text
时间 / 时区：
网关 MAC / 型号 / 固件版本：
目标型号 / MAC / 固件版本：
下发主题和完整 JSON（凭据脱敏）：
订阅主题 / taskId / 首条回执时间 / 原始回执：
波形包数、帧头、相邻接收间隔，或同步结束包：
OTA 下载进度 / 透传进度 / 最终回执 / 升级后版本：
停止或恢复配置的结果：
手工结果 / pytest 结果 / 对应日志时间段：
```

配置索引：[波形](../connect.yaml) · [同步](../datasync.yaml) · [参数](../parameters.yaml) · [持久化](../persistence.yaml) · [重启](../reboot.yaml) · [升级](../ota.yaml) · [GATT](../gatt.yaml) · [广播](../broadcast.yaml) · [测距](../connect_distance.yaml)。本文是当前配置快照，现场配置变更后应以实际配置为准。

## 8. 历史实测回执与上报对照（只读）

**本节全部用于比对，不要复制到发布窗口。** 发送时使用第 2～6 节的下行报文。下列来源均在 `logs/2026-12-22/`，文件名后的数字是行号。历史 taskId 与手动模板不同，按你本次实际发出的 taskId 查找。JSON 只调整缩进和字段顺序；节选和解析记录另行标注。

### 8.1 启动、波形与停止

回执主题 `VS/UPLINK/GE/CONNECT/RSP/4851EFFFFFFF`。同一次采集的三条消息来自 `test_20261222_134845.log`。

**启动成功 · 第 36 行**

```json
{
  "taskId": "ebddf163-42c8-4b68-bafb-d51474f7696d",
  "mac": "c4:d1:06:ff:ff:15",
  "result": 1,
  "usbmac": "4851EFFFFFFF",
  "action": "bcgstart"
}
```

**首包波形 · 第 44 行**，主题 `VS/UPLINK/GE/CONNECT/DATA/4851EFFFFFFF`。这是完整的 440 个十六进制字符，分 10 帧。该包没有 taskId，按网关、设备和接收时间匹配。

```json
{
  "usbmac": "4851EFFFFFFF",
  "device": [
    {
      "mac": "c4:d1:06:ff:ff:15",
      "data": "0614013F400CFFFF810004810101000808FF684300010614013F400CFFFF810004810101000808FF684300010614013F400CFFFF820005FA0101000808FF684300010614013F400CFFFF820005FA0101000808FF684300010614013F400CFFFF820003FF0101000808FF684300010614013F400CFFFF820003FF0101000808FF684300010614013F400CFFFF820002FF0101000808FF684300010614013F400CFFFF820002FF0101000808FF684300010614013F400CFFFF820005FF0101000808FF684300010614013F400CFFFF820005FF0101000808FF68430001"
    }
  ]
}
```

**停止成功 · 第 105 行**，与启动共用 taskId。

```json
{
  "taskId": "ebddf163-42c8-4b68-bafb-d51474f7696d",
  "mac": "c4:d1:06:ff:ff:15",
  "result": 1,
  "usbmac": "4851EFFFFFFF",
  "action": "bcgstop"
}
```

**另一次启动失败 · test_20261222_113242.log:64**。这里有明确失败回执，和等待超时分开记录。

```json
{
  "taskId": "08c15310-896e-4082-bbf4-3f37267d67ac",
  "mac": "c4:d1:06:ff:ff:15",
  "result": 0,
  "usbmac": "4851EFFFFFFF",
  "action": "bcgstart"
}
```

### 8.2 睡眠记录同步

`test_20261222_091030.log:33`，CONNECT/RSP 上的同步启动回执：

```json
{
  "taskId": "9ace4924-3b44-4dd6-a3f7-484be68bdab6",
  "mac": "c4:d1:06:ff:ff:15",
  "result": 1,
  "usbmac": "4851EFFFFFFF",
  "action": "datasync"
}
```

`VS/UPLINK/GE/CONNECT/SYNC/DATA/4851EFFFFFFF` 对应的日志记录了以下**解析字段**，没有保存完整 syncData 内容。表中两行属于上面同一任务，省略中间包。

| 来源行 | pkgSeq | isEnd | syncResult | syncDataCnt | connResult |
|---|---:|---|---|---:|---:|
| 37～38 | 1 | false | normal | 10 | 1 |
| 57～59 | 11 | true | complete | 4 | 1 |

第 60 行记录累计 104 条。此例结束包也带数据，统计时要包含最后 4 条。第 67 行收到停止回执：

```json
{
  "taskId": "9ace4924-3b44-4dd6-a3f7-484be68bdab6",
  "mac": "c4:d1:06:ff:ff:15",
  "result": 1,
  "usbmac": "4851EFFFFFFF",
  "action": "bcgstop"
}
```

### 8.3 配置查询、设置及拒绝

主题 `VS/UPLINK/GE/CONFIG/RSP/4851EFFFFFFF`。

**get 成功 · test_20261222_091512.log:40**。只保留以下实测字段，省略服务器配置等无关信息。注意此处 auto_reset_time 回读为数字，发送仍使用第 4 节的两位字符串。

```json
{
  "taskId": "6ed2c1d4-7fba-4f28-b78a-06a4ae9e3b92",
  "usbmac": "4851EFFFFFFF",
  "action": "get",
  "result": 1,
  "model": "VS-GE03-03",
  "version": "V1.0.0",
  "scan_report_time": 1,
  "filter_rssi": 100,
  "auto_reset_time": 4
}
```

**set 成功 · test_20261222_091512.log:153、156**。本次设置的是 `sm02_filter_mask=["C4D2"]`。回执不含实际配置值，还需新发 get 核对。

```json
{
  "taskId": "e63ba975-158f-4c2d-bb7c-662a1aa23d43",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "result": 1,
  "model": "VS-GE03-03",
  "version": "V1.0.0"
}
```

**set 被拒绝 · test_20261222_091222.log:102、105**。本次写入 `filter_rssi=999`，注意 failed 数组。

```json
{
  "taskId": "bbe96650-9c51-4773-b21a-f3daebc9c353",
  "usbmac": "4851EFFFFFFF",
  "action": "set",
  "result": 0,
  "failed": [
    "filter_rssi"
  ],
  "model": "VS-GE03-03",
  "version": "V1.0.0"
}
```

### 8.4 重启和恢复出厂

主题 `VS/UPLINK/GE/REBOOT/RSP/4851EFFFFFFF`。以下是两个不同任务的指令回执，广播是否恢复需要单独核对。

**普通重启 · test_20261222_091833.log:27**

```json
{
  "taskId": "59decec9-90e2-41eb-9f4d-c0d5848da883",
  "usbmac": "4851EFFFFFFF",
  "action": "reboot",
  "result": 1
}
```

**恢复出厂 · test_20261222_093151.log:64**

```json
{
  "taskId": "3d0c8361-fa76-47bd-a6a8-e9511565b2ae",
  "usbmac": "4851EFFFFFFF",
  "action": "reset_all",
  "result": 1
}
```

### 8.5 SC02 OTA 进度及结果

主题 `VS/UPLINK/GE/OTA/RSP/4851EFFFFFFF`。以下为**历史日志解析记录**，保留日志里的字段名和数值。解析器会处理百分比格式，无法从这段日志确定所有原始 JSON 类型。客户端对照使用 `taskId`、`msgType`、`downloadPercent`、`transferPercent`、`result`。日志中的 None 表示解析时未取得值。

**同一次成功升级** · `test_20261222_103212.log` 第 23、44、55 行。依次为下载 20%、透传 50%、最终成功。下载时 mac 为空，透传和结果带目标 MAC。

```text
{'task_id': 'a80527c4-7bfa-4774-9c0f-acbb84074b74', 'usbmac': '4851EFFFFFFF', 'target': 'SC02', 'mac': '', 'msg_type': 'progress', 'download_percent': '20%', 'transfer_percent': None, 'result': None}
{'task_id': 'a80527c4-7bfa-4774-9c0f-acbb84074b74', 'usbmac': '4851EFFFFFFF', 'target': 'SC02', 'mac': '48:52:ff:00:00:12', 'msg_type': 'progress', 'download_percent': '100%', 'transfer_percent': '50%', 'result': None}
{'task_id': 'a80527c4-7bfa-4774-9c0f-acbb84074b74', 'usbmac': '4851EFFFFFFF', 'target': 'SC02', 'mac': '48:52:ff:00:00:12', 'msg_type': 'result', 'download_percent': '100%', 'transfer_percent': '100%', 'result': '1'}
```

**两种失败的区别**。以下摘录自 GATT 用例真实解析日志，均为错误 Write UUID 场景。

| 文件及行号 | taskId | 下载 | 透传 | result | 记录方式 |
|---|---|---:|---|---:|---|
| test_20261222_134406.log:49 | `fb7df7fa-d532-4f38-aefa-b7fec010565f` | 100% | 0% | 0 | 下载完成后透传失败，结合正确 UUID 对照判断 |
| test_20261222_132753.log:564 | `d6f601fb-cd3f-44eb-b943-2673b9bcf2e7` | 0% | 未上报 | 0 | 任务提前失败，不能用来确认错误 UUID 生效 |

手工复核时分别保存下载、透传、结果三类原始消息。若只看到 result=1，仍应检查是否实际发生透传；确认安装版本还要查升级后设备版本。

## 9. Windows 独立监听与发布

安装支持 [这些参数的 MQTTX CLI](https://mqttx.app/docs/cli/get-started)，确保 PATH 中有 mqttx.exe 或 mqttx.cmd。保留同目录的 gateway_mqtt.ps1。无需启动 pytest。

1. 双击 gateway_mqtt.bat，连续回车两次，即可监听 120.24.27.76 端口 11883 的全部网关上行消息。第二次回车前也可以输入表中某个具体主题。按 Ctrl+C 停止。
2. 每次监听在 mqtt_logs 下新建独立的 UTF-8 .log 文件。终端和文件均沿用 MQTTX 默认格式，首行为 received_at、topic、qos、size，下一行为原始消息正文，消息之间保留空行。文件去除颜色控制码，逐行刷新。旧 JSONL 文件保留。日志持续增长，请留意磁盘空间。
3. 保持监听窗口打开，再双击 BAT 选 2。复制对应章节的完整发布主题和单行 JSON，核对 MAC 和内容后输入大写 YES。每次仅发布一次，QoS 0。正文临时保存在同目录，正常结束或捕获错误时删除。按对应章节在监听窗口核对回执，发布完成不代表设备执行成功。

订阅和发布均自动使用 root 和同目录 gateway_mqtt.local.txt 中的明文密码，请勿提交或分享该文件。仅在可信测试环境使用。此连接未启用 TLS，密码会作为 MQTTX 进程参数传递。请勿提交日志、临时文件或凭据。
