[CmdletBinding()]
param([Parameter(ValueFromRemainingArguments=$true)][string[]]$QueryArgs)
$ErrorActionPreference = 'Stop'
$game = Split-Path $PSScriptRoot -Parent
$python = Join-Path $game '.tools/pyradox/venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw "Missing toolkit Python: $python" }
Push-Location $game
try {
    & $python -X utf8 -m tools.stellaris_toolkit --game $game @QueryArgs
    $queryExitCode = $LASTEXITCODE
} finally { Pop-Location }
exit $queryExitCode
