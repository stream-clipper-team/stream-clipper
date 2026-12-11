<#
.SYNOPSIS
  Проверяет готовый StreamClipper.zip: распаковывает во временную папку, запускает
  "Stream Clipper.exe" и ждёт, пока программа поднимет свой локальный сервер.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File build\smoke_test_zip.ps1 -Zip dist\StreamClipper.zip
#>
param(
    [Parameter(Mandatory = $true)][string]$Zip,
    [int]$TimeoutSec = 90
)
$ErrorActionPreference = "Stop"

$work = Join-Path ([IO.Path]::GetTempPath()) ("sc-smoke-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory -Force -Path $work | Out-Null
Write-Host "Распаковываю в $work"
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path $Zip).Path, $work)

$app = Join-Path $work "StreamClipper"
$exe = Join-Path $app "Stream Clipper.exe"
if (-not (Test-Path -LiteralPath $exe)) { throw "в архиве нет 'StreamClipper\Stream Clipper.exe'" }
if (-not (Test-Path -LiteralPath (Join-Path $app "Прочитай меня.txt"))) { throw "в архиве нет 'Прочитай меня.txt'" }

Write-Host "Запускаю Stream Clipper.exe"
Start-Process -FilePath $exe -WorkingDirectory $app
$log = Join-Path $app "data\log.txt"
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$url = $null
while ((Get-Date) -lt $deadline -and -not $url) {
    Start-Sleep -Seconds 2
    if (Test-Path $log) {
        $m = Select-String -Path $log -Pattern "http://127\.0\.0\.1:\d+/" -Encoding UTF8 | Select-Object -First 1
        if ($m) { $url = $m.Matches[0].Value }
    }
}

$ok = $false
try {
    if (-not $url) { throw "программа не запустила сервер за $TimeoutSec с" }
    Write-Host "Сервер: $url"
    $ping = Invoke-RestMethod -Uri ($url + "api/ping") -TimeoutSec 10
    if (-not $ping.ok) { throw "сервер ответил неожиданно: $ping" }
    $page = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 10
    if ($page.Content -notmatch "updateBar") { throw "страница программы открылась без плашки обновлений" }
    Write-Host "Программа запустилась и отвечает." -ForegroundColor Green
    $ok = $true
} finally {
    if (Test-Path $log) { Write-Host "----- data\log.txt -----"; Get-Content $log -Encoding UTF8 | Select-Object -Last 40 }
    # закрываем только процессы, запущенные из временной папки
    Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith($app) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -and $_.CommandLine.Contains($app) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}
if (-not $ok) { exit 1 }
