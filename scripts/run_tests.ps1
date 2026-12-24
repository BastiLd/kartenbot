# Ohne Angabe laufen alle Tests, sonst nur die genannten:
#   run_tests.ps1 tests/test_smoke.py          (oder wie früher: tests.test_smoke)
#   run_tests.ps1 tests/test_smoke.py -k alpha (alles Weitere geht an pytest)
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$TestArgs
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $PSScriptRoot
$venvPython = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $venvPython)) {
    throw ".venv fehlt. Führe zuerst scripts/setup_windows.ps1 aus."
}

# Bewusst pytest: "unittest discover" übergeht alle Tests, die einfache Funktionen sind.
# So liefen lange nur 415 von 885 Tests, ohne dass es jemandem auffiel.
& $venvPython -c "import sys, importlib.util as u; sys.exit(not all(map(u.find_spec, ('pytest', 'xdist'))))"
if ($LASTEXITCODE -ne 0) {
    throw "Die Test-Werkzeuge fehlen. Führe einmal aus: scripts/setup_windows.ps1 -Dev"
}

# ESET hält die übersetzte Kopie von bot.py (__pycache__\bot.cpython-*.pyc) fälschlich für
# Schadsoftware. Ohne solche Kopien bleibt es ruhig.
if (-not $env:CI) { $env:PYTHONDONTWRITEBYTECODE = "1" }

Push-Location $root
try {
    if (-not $TestArgs -or $TestArgs.Count -eq 0) {
        & $venvPython -m pytest tests -q -n auto --dist loadfile
    } else {
        # @(...) ist nötig: Ein einzelnes Argument würde @targets sonst in Buchstaben zerlegen.
        $targets = @($TestArgs | ForEach-Object {
            if ($_ -match '^tests\.(\w+)$') { "tests/$($Matches[1]).py" } else { $_ }
        })
        & $venvPython -m pytest -q @targets
    }
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
