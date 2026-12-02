# The toolkit release builder fills in the URL, digest and selected host.
$ErrorActionPreference = 'Stop'
$kitUrl = '__KIT_URL__'
$kitSha = '__KIT_SHA__'
$agent = '__AGENT__'

function Find-BeamWeftPython {
    $candidates = @()
    $python = Get-Command python.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($python -and $python.Source -notlike '*\Microsoft\WindowsApps\python.exe') {
        $candidates += $python.Source
    }
    $registered = (Get-Item 'HKCU:\Software\Python\PythonCore\3.12\InstallPath' -ErrorAction SilentlyContinue)
    if ($registered) {
        $path = Join-Path $registered.GetValue('') 'python.exe'
        if (Test-Path -LiteralPath $path) { $candidates += $path }
    }
    # Ask the Windows launcher for installed executables. Running "py -3" on
    # recent launchers can install a new runtime even when we only intend to probe.
    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue
    if ($launcher) {
        foreach ($row in (& $launcher.Source -0p)) {
            if ($row -match '([A-Za-z]:\\.*\\python\.exe)\s*$' -and (Test-Path -LiteralPath $Matches[1])) {
                $candidates += $Matches[1]
            }
        }
    }
    foreach ($candidate in $candidates) {
        $interpreter = & $candidate -c "import sys; print(sys.executable) if sys.version_info >= (3, 11) else sys.exit(1)"
        if ($LASTEXITCODE -eq 0 -and $interpreter) { return $interpreter }
    }
}

$pythonPath = Find-BeamWeftPython
if (-not $pythonPath) {
    $winget = Get-Command winget.exe -CommandType Application -ErrorAction SilentlyContinue
    if (-not $winget) { throw 'Install Python 3.11 or newer for Windows, then run this command again.' }
    Write-Host 'Installing Python 3.12 for the current user using Windows Package Manager...'
    & $winget.Source install --id Python.Python.3.12 --exact --source winget --scope user --accept-package-agreements --accept-source-agreements
    if ($LASTEXITCODE -ne 0) { throw 'Python setup did not finish. Install Python 3.11+ and run this command again.' }
    $pythonPath = Find-BeamWeftPython
    if (-not $pythonPath) { throw 'Reopen PowerShell so it can find the installed Python, then run this command again.' }
}

$kit = Join-Path ([System.IO.Path]::GetTempPath()) ("BeamWeft-" + [guid]::NewGuid().ToString('N') + ".pyz")
try {
    & curl.exe __DOWNLOAD_FLAGS__ -fsSL $kitUrl -o $kit
    if ($LASTEXITCODE -ne 0) { throw 'Cannot download the Agent Toolkit. Check the release URL and network connection, or install the package supplied to you.' }
    if ((Get-FileHash -LiteralPath $kit -Algorithm SHA256).Hash -ne $kitSha) {
        throw 'Incomplete or changed download. Open the BeamWeft setup page again and copy the current command.'
    }
    & $pythonPath $kit --agent $agent
    if ($LASTEXITCODE -ne 0) { throw "BeamWeft setup exited with code $LASTEXITCODE. See the preceding installer message." }
} finally {
    if (Test-Path -LiteralPath $kit) { Remove-Item -LiteralPath $kit }
}
