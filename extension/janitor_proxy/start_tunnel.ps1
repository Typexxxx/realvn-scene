# Starts the Janitor bridge and a Cloudflare quick tunnel, prints what to paste into Janitor.
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$cf = Join-Path $here 'bin\cloudflared.exe'
$cfgPath = Join-Path $here 'config.json'
if (-not (Test-Path $cf)) { Write-Host "bin\cloudflared.exe is missing. Download it first (see README.md)."; exit 1 }
if (-not (Test-Path $cfgPath)) { Write-Host "config.json is missing. Copy config.example.json to config.json and fill it in."; exit 1 }
. (Join-Path $here 'find_python.ps1')
try { $py = Find-BridgePython } catch { Write-Host $_.Exception.Message; exit 1 }
$proxyLog = Join-Path $env:TEMP 'janitor_proxy.log'
$tunnelLog = Join-Path $env:TEMP 'janitor_tunnel.log'
Remove-Item $proxyLog, $tunnelLog -ErrorAction SilentlyContinue

$p = Start-Process cmd.exe -ArgumentList '/c', "`"`"$py`" `"$here\proxy.py`" > `"$proxyLog`" 2>&1`"" -WindowStyle Hidden -PassThru
Start-Sleep -Seconds 3
if ($p.HasExited) { Write-Host "Proxy stopped at start. See $proxyLog"; Get-Content $proxyLog -Tail 5; exit 1 }
$cfg = Get-Content $cfgPath -Raw | ConvertFrom-Json
$t = Start-Process cmd.exe -ArgumentList '/c', "`"`"$cf`" tunnel --url http://127.0.0.1:$($cfg.port) > `"$tunnelLog`" 2>&1`"" -WindowStyle Hidden -PassThru

$url = $null
for ($i = 0; $i -lt 30 -and -not $url; $i++) {
    Start-Sleep -Seconds 1
    if (Test-Path $tunnelLog) {
        $m = Select-String -Path $tunnelLog -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1
        if ($m) { $url = $m.Matches[0].Value }
    }
}
if (-not $url) { Write-Host "No tunnel URL after 30 s. See $tunnelLog"; Write-Host "Stop with: taskkill /PID $($p.Id) /T /F  and  taskkill /PID $($t.Id) /T /F"; exit 1 }
Write-Host "URL:     $url/v1/chat/completions"
Write-Host "API key: $($cfg.proxy_key)"
Write-Host "Model:   $($cfg.model)"
Write-Host "Started PIDs: proxy $($p.Id), tunnel $($t.Id). Stop each with: taskkill /PID <id> /T /F (never by image name)."
