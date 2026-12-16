# Contacts sorter: Windows installer. Read it before you run it; it is short.
#
# What it does, in order:
#   1. Finds Python 3.9+ (skipping the Microsoft Store placeholder). If none, offers to install
#      Python 3.13 for your user only with winget (no admin rights), after you type Y.
#   2. Gets the code: uses this folder if install.ps1 sits next to start.bat (you downloaded the ZIP),
#      otherwise downloads the latest ZIP from GitHub into %LOCALAPPDATA%\ContactsSorter.
#      Updating keeps your data\, exports\, profile.json, settings.json and .venv\.
#   3. Creates .venv\ and installs requirements.txt into it.
#   4. Adds "Contacts Sorter" shortcuts to your Desktop and Start menu, runs the setup check, opens it.
# It never needs admin rights, never changes system settings and never reads your contact files.
#
# Run: double-click install.bat, or in PowerShell:  powershell -ExecutionPolicy Bypass -File .\install.ps1
param(
    [string]$InstallDir = (Join-Path $env:LOCALAPPDATA 'ContactsSorter'),
    [string]$Repo = 'ngupta1137/contacts-sorter-public',
    [string]$Ref = 'main',
    [switch]$NoShortcut,
    [switch]$NoLaunch,
    [switch]$Yes
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with the progress bar on
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

function Say($m) { Write-Host "  $m" }
function Fail($m) { Write-Host "`n  $m`n" -ForegroundColor Red; exit 1 }

function Test-Python([string[]]$cmd) {
    # True when the command is a real Python 3.9+. The Store placeholder in WindowsApps prints a message instead.
    try {
        $exe = $cmd[0]; $rest = @(); if ($cmd.Count -gt 1) { $rest = $cmd[1..($cmd.Count - 1)] }
        $src = (Get-Command $exe -ErrorAction Stop).Source
        if ($src -like '*\WindowsApps\*') { return $false }
        $out = & $exe @rest -c 'import sys; print(sys.version_info >= (3, 9))' 2>$null
        return ($LASTEXITCODE -eq 0 -and "$out".Trim() -eq 'True')
    } catch { return $false }
}

function Find-Python {
    foreach ($c in @(@('py', '-3'), @('python'), @('python3'))) { if (Test-Python $c) { return , $c } }
    foreach ($v in '313', '312', '311', '310', '39') {
        $p = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$v\python.exe"
        if ((Test-Path $p) -and (Test-Python @($p))) { return , @($p) }
    }
    return $null
}

function Refresh-Path {
    $m = [Environment]::GetEnvironmentVariable('Path', 'Machine'); $u = [Environment]::GetEnvironmentVariable('Path', 'User')
    $env:Path = (@($m, $u) | Where-Object { $_ }) -join ';'
}

Write-Host "`nContacts sorter installer`n"

# 1. Python
$py = Find-Python
if (-not $py) {
    Say 'Python 3.9 or newer was not found.'
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        Fail 'Install Python from https://www.python.org/downloads/ (tick "Add python.exe to PATH"), then run this again.'
    }
    $ok = $Yes -or ((Read-Host '  Install Python 3.13 for your user with winget now? [Y/n]') -notmatch '^[nN]')
    if (-not $ok) { Fail 'Install Python from https://www.python.org/downloads/, then run this again.' }
    winget install --id Python.Python.3.13 -e --scope user --accept-package-agreements --accept-source-agreements
    Refresh-Path
    $py = Find-Python
    if (-not $py) { Fail 'Python was installed but cannot be found yet. Close this window, open a new one and run the installer again.' }
}
$pyExe = $py[0]; $pyArgs = @(); if ($py.Count -gt 1) { $pyArgs = $py[1..($py.Count - 1)] }
Say ("Python: " + (& $pyExe @pyArgs --version))

# 2. Code
$here = $PSScriptRoot
if ($here -and (Test-Path (Join-Path $here 'start.bat')) -and (Test-Path (Join-Path $here 'contacts_sorter'))) {
    $InstallDir = $here
    Say "Using the code in $InstallDir"
} else {
    $zipUrl = "https://github.com/$Repo/archive/refs/heads/$Ref.zip"
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("cs-" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $tmp | Out-Null
    try {
        Say "Downloading $zipUrl"
        Invoke-WebRequest -Uri $zipUrl -OutFile (Join-Path $tmp 'code.zip') -UseBasicParsing
        Expand-Archive -Path (Join-Path $tmp 'code.zip') -DestinationPath $tmp -Force
        $src = Get-ChildItem -Path $tmp -Directory | Select-Object -First 1
        if (-not $src -or -not (Test-Path (Join-Path $src.FullName 'start.bat'))) { Fail 'The download did not look like the contacts sorter.' }
        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        $keep = @('data', 'exports', 'profile.json', 'settings.json', '.venv')
        Get-ChildItem -Path $src.FullName -Force | Where-Object { $keep -notcontains $_.Name } | ForEach-Object {
            Copy-Item -Path $_.FullName -Destination $InstallDir -Recurse -Force
        }
        Say "Installed to $InstallDir (your data, exports, profile and settings are kept)"
    } finally {
        Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
    }
}

# 3. Packages
$venvPy = Join-Path $InstallDir '.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    Say 'Creating .venv'
    & $pyExe @pyArgs -m venv (Join-Path $InstallDir '.venv')
    if ($LASTEXITCODE -ne 0) { Fail 'Could not create the virtual environment.' }
}
Say 'Installing packages'
& $venvPy -m pip install -q --disable-pip-version-check -r (Join-Path $InstallDir 'requirements.txt')
if ($LASTEXITCODE -ne 0) { Fail 'Installing packages failed. Check your internet connection and run this again.' }

# 4. Shortcuts, check, launch
if (-not $NoShortcut) {
    $shell = New-Object -ComObject WScript.Shell
    $menu = Join-Path ([Environment]::GetFolderPath('Programs')) 'Contacts Sorter.lnk'
    $desk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Contacts Sorter.lnk'
    foreach ($lnk in @($desk, $menu)) {
        $s = $shell.CreateShortcut($lnk)
        $s.TargetPath = Join-Path $InstallDir 'start.bat'
        $s.WorkingDirectory = $InstallDir
        $s.Description = 'Sort your contacts on this computer'
        $s.Save()
    }
    Say 'Added "Contacts Sorter" to your Desktop and Start menu'
}
Write-Host ''
Push-Location $InstallDir
try { & $venvPy -m contacts_sorter.doctor } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { Fail 'The setup check found a problem (see above).' }
if (-not $NoLaunch) {
    Say 'Opening the dashboard. Close its window when you are done so the server stops.'
    Start-Process -FilePath (Join-Path $InstallDir 'start.bat') -WorkingDirectory $InstallDir
}
