[CmdletBinding()]
param([switch]$OneFile)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "python-windows.ps1")
$root = Split-Path -Parent $PSScriptRoot

Push-Location (Split-Path -Parent $PSScriptRoot)
try {
    if (-not [System.Runtime.InteropServices.RuntimeInformation]::IsOSPlatform(
        [System.Runtime.InteropServices.OSPlatform]::Windows
    )) { throw "Build this Windows executable on Windows." }

    $python = Initialize-ProjectEqEnvironment $root
    & $python -m pip install -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed." }
    & $python -X utf8 -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw "Automated tests failed." }

    $layout = if ($OneFile) { "--onefile" } else { "--onedir" }
    & $python -m PyInstaller --noconfirm --clean --windowed $layout `
        --name ProjectEQ --hidden-import keyring.backends.Windows --icon project_eq/assets/project-eq.ico `
        --add-data "project_eq/assets/project-eq.ico:project_eq/assets" main.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
    if ($OneFile) { Write-Host "Output: dist\ProjectEQ.exe" }
    else { Write-Host "Output: dist\ProjectEQ\ProjectEQ.exe (keep the entire folder)" }
}
finally {
    Pop-Location
}
