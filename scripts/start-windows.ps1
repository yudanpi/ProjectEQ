$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "python-windows.ps1")
$root = Split-Path -Parent $PSScriptRoot

try {
    $python = Initialize-ProjectEqEnvironment $root
    $dependenciesReady = & {
        $ErrorActionPreference = "Continue"
        & $python -c "import PySide6.QtWidgets, openai, pydantic, keyring, httpx" *> $null
        $LASTEXITCODE -eq 0
    }
    if (-not $dependenciesReady) {
        Write-Host "Installing Project EQ dependencies. This may take a few minutes..."
        & $python -m pip install -r (Join-Path $root "requirements.txt")
        if ($LASTEXITCODE -ne 0) { throw "Dependency installation failed. Check the pip output above." }
    }
    & $python (Join-Path $root "main.py")
    exit $LASTEXITCODE
}
catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
