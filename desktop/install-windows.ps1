# Install practiceOS on this Windows computer, to run quietly in the background. No admin rights needed.
#
#   In PowerShell (Start menu > type "PowerShell" > Enter), paste:
#   powershell -ExecutionPolicy Bypass -NoProfile -Command "irm https://raw.githubusercontent.com/dylntrnr/practiceos/main/desktop/install-windows.ps1 | iex"
#
# It puts practiceOS's code in %USERPROFILE%\practiceos-app ($env:PRACTICEOS_DIR to change it), keeps your
# practice's data in %USERPROFILE%\.practiceos ($env:POS_HOME to change it), starts it at every sign-in,
# adds practiceOS to the Start menu, and opens it.

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is far slower with its progress bar

$AppDir = if ($env:PRACTICEOS_DIR) { $env:PRACTICEOS_DIR } else { Join-Path $env:USERPROFILE 'practiceos-app' }
$DataDir = if ($env:POS_HOME) { $env:POS_HOME } else { Join-Path $env:USERPROFILE '.practiceos' }
$Archive = 'https://github.com/dylntrnr/practiceos/archive/refs/heads/main.zip'

function Fail([string]$Message) {
    Write-Host ''
    Write-Host $Message -ForegroundColor Red
    exit 1
}

# 1. Python 3.10 or newer. The "python" that opens the Microsoft Store is not Python: its version check fails.
$Py = $null
foreach ($c in @('py -3', 'python', 'python3')) {
    $parts = $c -split ' '
    $exe = $parts[0]
    $pre = @($parts | Select-Object -Skip 1)
    if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) { continue }
    try {
        # No double quotes in this argument: Windows PowerShell 5.1 passes them to programs wrongly.
        $out = & $exe @pre -c 'import sys; assert sys.version_info >= (3, 10); print(sys.executable)' 2>$null
    } catch {
        continue
    }
    if ($LASTEXITCODE -eq 0 -and $out -and (Test-Path -LiteralPath ($out | Select-Object -Last 1).Trim())) {
        $Py = ($out | Select-Object -Last 1).Trim()
        break
    }
}
if (-not $Py) {
    Fail @'
practiceOS needs Python 3.10 or newer, and this computer does not have it yet.

  1. Go to https://www.python.org/downloads/windows/
  2. Download the latest "Windows installer (64-bit)" and open it.
  3. On its first screen, tick "Add python.exe to PATH", then click "Install Now".
     (It installs for you only; no admin rights needed.)
  4. Close this window, open PowerShell again, and run this installer again.

Or, in PowerShell:  winget install Python.Python.3.12
'@
}
$version = & $Py -c 'import sys; print(sys.version.split()[0])'
Write-Host "Using Python: $Py ($version)"

# 2. The code: copied from this folder when the installer is run from a copy of practiceOS, else downloaded.
$Here = $null
if ($PSScriptRoot) {
    $parent = Split-Path -Parent $PSScriptRoot
    if (Test-Path -LiteralPath (Join-Path $parent 'practiceos\__init__.py')) { $Here = $parent }
}
$full = [System.IO.Path]::GetFullPath($AppDir).TrimEnd('\')
if ($full -eq [System.IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\') -or $full.Length -le 3) {
    Fail "PRACTICEOS_DIR must be a folder of its own, not $AppDir"
}
if ((Test-Path -LiteralPath $AppDir) -and -not (Test-Path -LiteralPath (Join-Path $AppDir 'practiceos\__init__.py'))) {
    Fail "$AppDir exists and is not a practiceOS folder. Move it away, or set PRACTICEOS_DIR to another folder."
}
$Tmp = Join-Path ([System.IO.Path]::GetTempPath()) ("practiceos-" + [guid]::NewGuid().ToString('N'))
$New = "$full.new-" + [guid]::NewGuid().ToString('N')   # next to the final folder, so the move stays on one drive
New-Item -ItemType Directory -Path $Tmp | Out-Null
New-Item -ItemType Directory -Path $New -Force | Out-Null
try {
    $skip = $false
    if ($Here -and ([System.IO.Path]::GetFullPath($Here).TrimEnd('\') -eq $full)) {
        Write-Host "practiceOS is already in $AppDir"
        $skip = $true
    } elseif ($Here) {
        Write-Host "Copying practiceOS from $Here"
        Get-ChildItem -LiteralPath $Here -Force | Where-Object { $_.Name -ne '.git' } |
            Copy-Item -Destination $New -Recurse -Force
    } else {
        Write-Host 'Downloading practiceOS from github.com/dylntrnr/practiceos'
        [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
        $zip = Join-Path $Tmp 'practiceos.zip'
        try {
            Invoke-WebRequest -Uri $Archive -OutFile $zip -UseBasicParsing
        } catch {
            Fail "The download failed. Check the internet connection and try again. ($($_.Exception.Message))"
        }
        $x = Join-Path $Tmp 'x'
        Expand-Archive -LiteralPath $zip -DestinationPath $x -Force
        $top = Get-ChildItem -LiteralPath $x -Directory | Select-Object -First 1
        if (-not $top -or -not (Test-Path -LiteralPath (Join-Path $top.FullName 'practiceos\__init__.py'))) {
            Fail 'The download did not contain practiceOS. Try again later.'
        }
        Get-ChildItem -LiteralPath $top.FullName -Force | Copy-Item -Destination $New -Recurse -Force
    }
    if (-not $skip) {
        if (Test-Path -LiteralPath $AppDir) { Remove-Item -LiteralPath $AppDir -Recurse -Force }
        Move-Item -LiteralPath $New -Destination $full
    }
} finally {
    Remove-Item -LiteralPath $Tmp -Recurse -Force -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $New) { Remove-Item -LiteralPath $New -Recurse -Force -ErrorAction SilentlyContinue }
}

# 3. The two names, asked only the first time. They go to Python through the environment, so quotes in a
#    name are never mangled on the way.
if (-not (Test-Path -LiteralPath (Join-Path $DataDir 'config.json'))) {
    while (-not $env:PRACTICEOS_PRACTICE) { $env:PRACTICEOS_PRACTICE = (Read-Host 'Practice name (e.g. Smith Eye Care)').Trim() }
    while (-not $env:PRACTICEOS_OWNER) { $env:PRACTICEOS_OWNER = (Read-Host 'Your name (e.g. Dr. Jane Smith)').Trim() }
    if (-not $env:PRACTICEOS_PACK) { $env:PRACTICEOS_PACK = (Read-Host 'Medical practice or therapy practice? (medical/therapy)').Trim() }
    if ($env:PRACTICEOS_PACK -like 't*') { $env:PRACTICEOS_PACK = 'therapy' } else { $env:PRACTICEOS_PACK = 'clinic' }
}

# 4. Install: start-at-sign-in for the server and the scheduler, the Start menu entry, then open it.
Set-Location -LiteralPath $AppDir
$env:PYTHONPATH = $AppDir
& $Py -m practiceos.desktop install
if ($LASTEXITCODE -ne 0) { Fail 'practiceOS could not be installed: see the message above.' }
& $Py -m practiceos.desktop open
if ($LASTEXITCODE -ne 0) { Write-Host 'Open practiceOS from the Start menu.' }
Write-Host ''
Write-Host 'Done. practiceOS is in your Start menu and starts by itself when you sign in.'
