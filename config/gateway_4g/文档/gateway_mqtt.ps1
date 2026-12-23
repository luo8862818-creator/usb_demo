# 通过 gateway_mqtt.bat 启动。独立工具只向控制台写运行提示，消息单独落盘。
$ErrorActionPreference = 'Stop'
$utf8 = [Text.UTF8Encoding]::new($false)
$OutputEncoding = [Console]::OutputEncoding = $utf8
$broker = '120.24.27.76'
$port = 11883
$topic = 'VS/UPLINK/GE/#'
try {
    Write-Host "检查 MQTTX CLI，目标 $broker 端口 $port"
    $cli = Get-Command mqttx.exe, mqttx.cmd -ErrorAction SilentlyContinue | Select-Object -First 1
    if (!$cli) {
        throw '找不到 mqttx.exe 或 mqttx.cmd，请安装 MQTTX CLI 并加入 PATH 后重开窗口。'
    }
    $mode = Read-Host '回车或 1 持续订阅，2 单次发布'
    if ($mode -eq '2') {
        $topic = Read-Host '发布主题（完整主题，不允许通配符）'
        if ([string]::IsNullOrWhiteSpace($topic) -or $topic -match '[+#]') {
            throw '发布主题为空或含有通配符。'
        }
        $body = Read-Host '消息内容（单行 JSON 或文本，直接粘贴即可）'
        if (!$body) { throw '消息不能为空。' }
        Write-Host "将向 $topic 发布一次，内容为 $body"
        if ((Read-Host '输入 YES 确认发送，其他输入取消') -cne 'YES') {
            Write-Host "已取消发布 $topic"
            return
        }
    } elseif ($mode -eq '' -or $mode -eq '1') {
        $filter = Read-Host "订阅主题（回车使用 $topic）"
        if ($filter) { $topic = $filter }
    } else {
        throw '请选择 1 或 2。'
    }

    # 订阅和发布共用本地凭据，禁止输出连接参数。限制 cmd 包装器的特殊字符。
    $password = [IO.File]::ReadAllText((Join-Path $env:GW_DOC 'gateway_mqtt.local.txt')).TrimEnd()
    if (!$password) { throw '密码不能为空。' }
    if ($cli.Name -like '*.cmd' -and ($topic + $password) -match '[&|<>^"%!()]') {
        throw '主题或密码含 CMD 特殊字符，请使用 mqttx.exe。'
    }
    $connection = @('-h', $broker, '-p', $port, '-u', 'root', '-P', $password, '-t', $topic)
    if ($mode -eq '2') {
        # 通过临时文件原样传递正文，避免 CMD 解析双引号或管道附加换行，发布后清理。
        Write-Host "调用 mqttx pub，主题 $topic，QoS 0"
        $temp = Join-Path $env:GW_DOC ("payload-" + [guid]::NewGuid() + '.tmp')
        try {
            [IO.File]::WriteAllText($temp, $body, $utf8)
            & $cli.Source pub @connection --file-read $temp
            if ($LASTEXITCODE -ne 0) { throw "发布失败，退出码 $LASTEXITCODE" }
        } finally {
            if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
        }
        Write-Host "MQTTX 已完成发布 $topic，请在订阅窗口核对设备回执。"
        Read-Host '回车退出' | Out-Null
        return
    }

    $folder = Join-Path $env:GW_DOC 'mqtt_logs'
    [IO.Directory]::CreateDirectory($folder) | Out-Null
    $file = Join-Path $folder ("received_$(Get-Date -Format yyyyMMdd_HHmmss_fff)_$PID.log")
    Write-Host "持续订阅 $topic，无超时，按 Ctrl+C 停止。日志 $file"
    # 沿用 MQTTX 默认输出，保留消息头、正文和空行，不再逐行封装 JSON。
    $writer = [IO.StreamWriter]::new($file, $false, $utf8)
    try {
        $writer.AutoFlush = $true
        & $cli.Source sub @connection | ForEach-Object {
            # 文件去除终端颜色控制码，原始 JSON 正文无需反转义。
            $line = $_ -replace '\x1b\[[0-9;]*m', ''
            $writer.WriteLine($line)
            Write-Host $_
        }
    } finally {
        $writer.Dispose()
        Write-Host "订阅结束，主题 $topic，日志已关闭 $file"
    }
    if ($LASTEXITCODE -ne 0) { throw "订阅失败，退出码 $LASTEXITCODE" }
} catch {
    Write-Host "操作失败，主题 $topic，原因 $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
