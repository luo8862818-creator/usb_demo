param(
    [ValidatePattern('^\d{8}-\d{6}-\d{6}$')]
    [string]$RunId
)

# 只读取已生成的结果，不调用 pytest，不连接设备。未指定批次时选择最新的非空批次。
$ErrorActionPreference = 'Stop'
$results = Join-Path $PSScriptRoot 'allure-results'
if (-not (Test-Path -LiteralPath $results -PathType Container)) {
    throw '尚无公共报告目录，请先安装 allure-pytest 并执行选定的用例。'
}
$runs = Get-ChildItem -LiteralPath $results -Directory | Sort-Object Name -Descending
$selected = $null
foreach ($run in $runs) {
    if ($run.Name -notmatch '^\d{8}-\d{6}-\d{6}$') { continue }
    if ($RunId -and $run.Name -ne $RunId) { continue }
    if (Get-ChildItem -LiteralPath $run.FullName -File -Filter '*-result.json') {
        $selected = $run
        break
    }
}
if (-not $selected) { throw '没有找到包含用例结果的批次，请核对批次号和测试输出。' }

# 优先打开 pytest 已生成的独立 HTML，旧批次仅有 JSON 时补生成一次。
$output = Join-Path $PSScriptRoot "allure-report/$($selected.Name)"
$index = Join-Path $output 'index.html'
if (Test-Path -LiteralPath $index -PathType Leaf) {
    Write-Host "打开报告 $index"
    Invoke-Item -LiteralPath $index
    return
}
if (Test-Path -LiteralPath $output) {
    # 旧版报告可能已有子目录，禁止清空历史快照。
    $output = Join-Path $output 'standalone'
    $index = Join-Path $output 'index.html'
    if (Test-Path -LiteralPath $index -PathType Leaf) {
        Invoke-Item -LiteralPath $index
        return
    }
}
$cli = Join-Path $PSScriptRoot 'tools/node_modules/allure-commandline/dist/bin/allure.bat'
if (-not (Test-Path -LiteralPath $cli -PathType Leaf)) {
    throw '请在项目根目录执行 npm.cmd ci --prefix reports/tools --ignore-scripts，并确认 Java 可用。'
}
Write-Host "读取测试结果 $($selected.FullName)"
& $cli generate $selected.FullName --single-file -o $output
if ($LASTEXITCODE -ne 0) { throw "生成报告失败，退出码 $LASTEXITCODE" }
Write-Host "报告已生成 $index"
Invoke-Item -LiteralPath $index
