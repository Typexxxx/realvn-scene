# The REALVN Scene installer, for the PC you play on. Needs no admin rights and is safe to run again.
# It asks yes/no before every download. The parameters are for testing.
param(
    [string]$ExtensionDir = (Join-Path ([Environment]::GetFolderPath('MyDocuments')) 'REALVN Scene\janitor_extension'),
    [string]$StDir,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$installed = @(); $missing = @(); $failed = $false
function Ask($question) { (Read-Host "$question (y/n)") -match '^[yY]' }

# Copies every file of $from over $to. New copies are written beside the old files first and swapped in
# only when all are there; any failure puts the old files back. No folder is ever deleted.
function Install-Files($from, $to) {
    $root = (Get-Item -LiteralPath $from).FullName
    $files = @(Get-ChildItem -LiteralPath $root -Recurse -File)
    $targets = @($files | ForEach-Object { Join-Path $to $_.FullName.Substring($root.Length + 1) })
    $swapped = @(); $done = $false
    try {
        for ($i = 0; $i -lt $files.Count; $i++) {
            New-Item -ItemType Directory -Path (Split-Path -Parent $targets[$i]) -Force | Out-Null
            Copy-Item -LiteralPath $files[$i].FullName -Destination "$($targets[$i]).new" -Force
        }
        foreach ($t in $targets) {
            $had = Test-Path -LiteralPath $t
            if ($had) { Move-Item -LiteralPath $t -Destination "$t.old" -Force }
            $swapped += @{ path = $t; had = $had }
            Move-Item -LiteralPath "$t.new" -Destination $t
        }
        $done = $true
    } finally {
        if (-not $done) {
            foreach ($s in $swapped) {
                if ($s.had) { Move-Item -LiteralPath "$($s.path).old" -Destination $s.path -Force }
                elseif (Test-Path -LiteralPath $s.path) { Remove-Item -LiteralPath $s.path -Force }
            }
        }
        foreach ($t in $targets) {
            if (Test-Path -LiteralPath "$t.new") { Remove-Item -LiteralPath "$t.new" -Force }
            if ($done -and (Test-Path -LiteralPath "$t.old")) { Remove-Item -LiteralPath "$t.old" -Force }
        }
    }
}

# 1. The browser extension, always in the same place so that updates land in the same folder
$first = -not (Test-Path -LiteralPath (Join-Path $ExtensionDir 'manifest.json'))
try {
    Install-Files (Join-Path $here 'janitor_extension') $ExtensionDir
    $installed += "Browser extension: $ExtensionDir"
} catch {
    $failed = $true
    $missing += "Browser extension (an old version, if there was one, is unchanged): $($_.Exception.Message)"
}

# 2. SillyTavern (optional) and its add-on
function Get-SillyTavern($dir) {
    $major = 0
    if (Get-Command node -ErrorAction SilentlyContinue) { $major = [int](((& node --version) -replace '^v', '').Split('.')[0]) }
    if ($major -lt 18) {
        Write-Host 'Node.js 18 or newer is needed for SillyTavern. Install the LTS version from https://nodejs.org and then run this installer again.'
        if (-not $NoBrowser) { Start-Process 'https://nodejs.org' }
        return
    }
    # official release from the SillyTavern GitHub project
    $tmp = Join-Path $env:TEMP ('st_download_' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    Invoke-WebRequest 'https://github.com/SillyTavern/SillyTavern/archive/refs/heads/release.zip' -OutFile (Join-Path $tmp 'st.zip')
    Expand-Archive (Join-Path $tmp 'st.zip') -DestinationPath $tmp
    New-Item -ItemType Directory -Path $dir -Force | Out-Null
    Get-ChildItem (Join-Path $tmp 'SillyTavern-release') | Move-Item -Destination $dir
    Remove-Item $tmp -Recurse -Force
}
try {
    if (-not $StDir) {
        $default = Join-Path $env:USERPROFILE 'SillyTavern'
        $StDir = Read-Host "SillyTavern folder [$default]"
        if (-not $StDir) { $StDir = $default }
        $StDir = $StDir.Trim('"')
    }
    $server = Join-Path $StDir 'server.js'
    if (-not (Test-Path -LiteralPath $server)) {
        Write-Host "SillyTavern was not found in $StDir. It is optional."
        if (Ask "Download SillyTavern from github.com/SillyTavern/SillyTavern into $StDir ?") { Get-SillyTavern $StDir }
    }
    if (Test-Path -LiteralPath $server) {
        $addon = Join-Path $StDir 'public\scripts\extensions\third-party\scene-memory'
        Install-Files (Join-Path $here 'addon') $addon
        $installed += "SillyTavern add-on: $addon"
        if (-not (Test-Path -LiteralPath (Join-Path $StDir 'node_modules'))) {
            if (Ask 'Run npm install now (downloads SillyTavern parts, a few minutes)?') {
                Push-Location -LiteralPath $StDir; npm install --no-audit --no-fund; Pop-Location
            } else { $missing += 'SillyTavern parts (npm install): run this installer again and answer y' }
        }
        $start = Join-Path $StDir 'Start SillyTavern.cmd'
        if (-not (Test-Path -LiteralPath $start)) {
            Set-Content -LiteralPath $start -Encoding ASCII -Value "@echo off`r`ncd /d `"%~dp0`"`r`nnode server.js`r`npause"
        }
    } else {
        $missing += 'SillyTavern add-on: no SillyTavern (run this installer again once you have it)'
    }
} catch {
    $failed = $true
    $missing += "SillyTavern add-on (an old version, if there was one, is unchanged): $($_.Exception.Message)"
}

# 3. The one step a script cannot do
if (-not $NoBrowser) {
    $browser = @(
        "$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
        "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe",
        "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
        "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
        "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($browser) { try { Start-Process $browser 'chrome://extensions' } catch { } }
}

# 4. Summary
Write-Host ''
Write-Host '--- Summary ---'
foreach ($line in $installed) { Write-Host "Installed: $line" }
foreach ($line in $missing) { Write-Host "Not installed: $line" }
if (Test-Path -LiteralPath (Join-Path $ExtensionDir 'manifest.json')) {
    Write-Host 'What to do now, in Brave or Chrome (type brave://extensions or chrome://extensions if the page did not open):'
    if ($first) {
        Write-Host '  Turn on "Developer mode", click "Load unpacked" and pick this folder:'
    } else {
        Write-Host '  Press "Reload" on REALVN Scene, then reload Janitor. Not listed? Turn on "Developer mode", click "Load unpacked" and pick this folder:'
    }
    Write-Host "  $ExtensionDir"
}
if ($StDir -and (Test-Path -LiteralPath (Join-Path $StDir 'Start SillyTavern.cmd'))) { Write-Host "  Start SillyTavern with: $StDir\Start SillyTavern.cmd" }
if ($failed) { exit 1 }
exit 0
