# Which Python runs the bridge: $env:REALVN_PYTHON if set, else `python` on PATH. Throws a message the user can act on.
function Find-BridgePython {
    $py = $env:REALVN_PYTHON
    if (-not $py) { $py = (Get-Command python -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1).Source }
    if (-not $py -or -not (Get-Command $py -ErrorAction SilentlyContinue)) {
        throw 'Python was not found. Install Python 3 from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), or set REALVN_PYTHON to the full path of your python.exe.'
    }
    $ErrorActionPreference = 'SilentlyContinue'  # a failing import writes to stderr; the exit code is what counts
    & $py -c "import aiohttp, PIL" 2>&1 | Out-Null
    if ($LASTEXITCODE -ne 0) {
        throw "$py cannot import aiohttp and Pillow. In the janitor_proxy folder run: `"$py`" -m pip install -r requirements.txt"
    }
    return $py
}
