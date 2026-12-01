function Test-ProjectEqPython {
    param([string]$Executable, [string[]]$Prefix = @())

    # A failed probe is expected if a launcher is installed without Python 3.12.
    try {
        $ErrorActionPreference = "Continue"
        $probe = 'import sys, venv; sys.exit(0 if sys.version_info[:2] == (3,12) and sys.maxsize > 2**32 else 1)'
        & $Executable @Prefix -I -c $probe *> $null
        return $LASTEXITCODE -eq 0
    }
    catch {
        return $false
    }
}

function Find-ProjectEqPython {
    if ($env:PROJECT_EQ_PYTHON) {
        if ((Test-Path -LiteralPath $env:PROJECT_EQ_PYTHON -PathType Leaf) -and
            (Test-ProjectEqPython $env:PROJECT_EQ_PYTHON)) {
            return @{ Executable = $env:PROJECT_EQ_PYTHON; Prefix = @() }
        }
        throw "PROJECT_EQ_PYTHON must point to a working 64-bit Python 3.12 python.exe."
    }

    $launcher = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1
    if ($launcher -and (Test-ProjectEqPython $launcher.Source -Prefix @("-3.12"))) {
        return @{ Executable = $launcher.Source; Prefix = @("-3.12") }
    }

    $candidates = @(
        Get-Command -Name @("python.exe", "python3.exe") -CommandType Application -All -ErrorAction SilentlyContinue |
            Where-Object { $_.Source -notmatch '\\Microsoft\\WindowsApps\\[^\\]+$' } |
            Select-Object -ExpandProperty Source
    )
    foreach ($key in @(
        "HKCU:\Software\Python\PythonCore\3.12\InstallPath",
        "HKLM:\Software\Python\PythonCore\3.12\InstallPath"
    )) {
        $install = Get-Item -LiteralPath $key -ErrorAction SilentlyContinue
        if ($install) {
            $candidates += $install.GetValue("ExecutablePath")
            $directory = $install.GetValue("")
            if ($directory) { $candidates += Join-Path $directory "python.exe" }
        }
    }
    if ($env:LOCALAPPDATA) {
        $candidates += Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    }
    if ($env:ProgramFiles) {
        $candidates += Join-Path $env:ProgramFiles "Python312\python.exe"
    }
    foreach ($candidate in ($candidates | Where-Object { $_ } | Select-Object -Unique)) {
        if ((Test-Path -LiteralPath $candidate -PathType Leaf) -and (Test-ProjectEqPython $candidate)) {
            return @{ Executable = $candidate; Prefix = @() }
        }
    }

    throw "64-bit Python 3.12 was not found. Install the Windows installer (64-bit), then run this script again: https://www.python.org/downloads/release/python-31210/"
}

function Initialize-ProjectEqEnvironment {
    param([string]$Root)

    $venv = Join-Path $Root ".venv"
    $python = Join-Path $venv "Scripts\python.exe"
    if ((Test-Path -LiteralPath $python -PathType Leaf) -and (Test-ProjectEqPython $python)) {
        return $python
    }

    if (Test-Path -LiteralPath $venv) {
        throw "The existing .venv cannot run 64-bit Python 3.12. Rename the .venv folder and launch Project EQ again."
    }

    $interpreter = Find-ProjectEqPython
    $prefix = $interpreter.Prefix
    Write-Host "Creating the Project EQ environment..."
    & $interpreter.Executable @prefix -m venv $venv | Out-Host
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $python -PathType Leaf)) {
        throw "Virtual environment creation failed. If a partial .venv folder exists, rename it before retrying."
    }
    return $python
}
