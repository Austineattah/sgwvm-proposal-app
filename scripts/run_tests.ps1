$ErrorActionPreference = "Stop"

$pythonExe = Join-Path $PSScriptRoot "..\env\Scripts\python.exe"
$pythonExe = (Resolve-Path $pythonExe).Path

$appTestSuites = @(
    "tests/test_international_staging.py",
    "tests/test_onboarding_review.py",
    "tests/test_public_gateway_presentation.py",
    "tests/test_session_security.py"
)

Write-Host "Running dossier summary panel tests..."
& $pythonExe -m pytest -q "tests/test_dossier_summary_panel.py"
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

foreach ($suite in $appTestSuites) {
    Write-Host "Running isolated AppTest suite: $suite"
    & $pythonExe -m pytest -q $suite
    if ($LASTEXITCODE -ne 0) {
        exit $LASTEXITCODE
    }
}

Write-Host "All isolated test suites passed."
