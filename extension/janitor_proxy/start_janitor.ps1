# Starts the bridge. Default: also publishes it over Tailscale for Janitor. -LocalOnly: bridge only, for SillyTavern on this computer.
param([switch]$LocalOnly)
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
. (Join-Path $here 'find_python.ps1')
$tailscale = Join-Path $env:ProgramFiles 'Tailscale\tailscale.exe'
$proxyLog = Join-Path $env:TEMP 'janitor_proxy.log'

if (-not (Test-Path (Join-Path $here 'config.json'))) {
    Write-Host 'config.json is missing. Copy config.example.json to config.json and paste your OpenRouter key.'
    exit 1
}

try {
    $null = Invoke-WebRequest 'http://127.0.0.1:8188/' -UseBasicParsing -TimeoutSec 3
} catch {
    Write-Host 'ComfyUI is not answering at http://127.0.0.1:8188. Install it from https://github.com/comfyanonymous/ComfyUI, add this project''s comfyui_node, start it, then run this again.'
    exit 1
}

function Test-ProxyReady {
    try {
        $reply = Invoke-WebRequest 'http://127.0.0.1:8790/v1/chat/completions' -Method Options -UseBasicParsing -TimeoutSec 1
        return $reply.StatusCode -eq 204
    } catch {
        return $false
    }
}

if (-not (Test-ProxyReady)) {
    try { $py = Find-BridgePython } catch { Write-Host $_.Exception.Message; exit 1 }
    $command = '""{0}" "{1}\proxy.py" > "{2}" 2>&1"' -f $py, $here, $proxyLog
    $proxy = Start-Process cmd.exe -ArgumentList '/c', $command -WindowStyle Hidden -PassThru
    $timer = [Diagnostics.Stopwatch]::StartNew()
    $ready = $false
    while ($timer.ElapsedMilliseconds -le 19000 -and -not $proxy.HasExited) {
        $ready = Test-ProxyReady
        if ($ready) { break }
        Start-Sleep -Milliseconds 250
    }
    if (-not $ready) {
        Write-Host "Proxy did not answer on port 8790. See $proxyLog"
        Get-Content -LiteralPath $proxyLog -Tail 20 -ErrorAction SilentlyContinue
        exit 1
    }
}

if ($LocalOnly) {
    Write-Host 'SillyTavern Custom chat source: http://127.0.0.1:8790/st/v1'
    Write-Host 'API key: the "proxy_key" in config.json'
    exit 0
}

if (-not (Test-Path $tailscale)) {
    Write-Host 'Tailscale is not installed. Janitor needs it: install from https://tailscale.com/download and sign in. For SillyTavern on this computer only, run: start_janitor.ps1 -LocalOnly'
    exit 1
}

# Tailscale's service only connects while its tray app is open; with the app closed its state stays "NoState".
function Get-TailscaleState { ((& $tailscale status --json) -join [Environment]::NewLine | ConvertFrom-Json).BackendState }
if ((Get-TailscaleState) -ne 'Running') {
    Write-Host 'Tailscale is not connected. Opening it...'
    Start-Process (Join-Path $env:ProgramFiles 'Tailscale\tailscale-ipn.exe')
    for ($i = 0; $i -lt 60 -and (Get-TailscaleState) -ne 'Running'; $i++) { Start-Sleep -Milliseconds 500 }
    if ((Get-TailscaleState) -ne 'Running') {
        Write-Host 'Tailscale is still off, so Janitor cannot reach this PC. Click its icon near the clock, sign in or press Connect, then run this again.'
        exit 1
    }
}

& $tailscale serve --bg 8790
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$statusJson = & $tailscale serve status --json
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Could not read Tailscale Serve status.'
    exit $LASTEXITCODE
}
$status = $statusJson -join [Environment]::NewLine | ConvertFrom-Json -ErrorAction Stop
foreach ($site in $status.Web.PSObject.Properties) {
    $target = $site.Value.Handlers.'/'.Proxy
    if ($site.Name -match '^[a-z0-9.-]+\.ts\.net:443$' -and $target -match '^http://(127\.0\.0\.1|localhost):8790/?$') {
        $address = 'https://' + ($site.Name -replace ':443$', '')
        Write-Host "Paste this into Janitor once: $address/v1/chat/completions"
        exit 0
    }
}
Write-Host 'Tailscale Serve did not report an HTTPS .ts.net address for port 8790. Check MagicDNS and HTTPS Certificates.'
exit 1
