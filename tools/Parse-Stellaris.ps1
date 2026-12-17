[CmdletBinding()]
param([Parameter(Mandatory,Position=0)][string[]]$Path)
$ErrorActionPreference = 'Stop'
if ([Environment]::Version.Major -lt 9) { throw 'Use PowerShell 7 on .NET 9 or newer for the bundled CWTools 0.10.31 library.' }
$assembly = [Reflection.Assembly]::LoadFrom((Join-Path $PSScriptRoot 'vscode/extension/bin/server/win-x64/CWTools.dll'))
$parse = $assembly.GetType('CWTools.Parser.CKParser').GetMethod('parseFile')
$failed = $false
foreach ($entry in $Path) {
    $item = Get-Item -LiteralPath $entry
    $files = if ($item.PSIsContainer) { Get-ChildItem -LiteralPath $item.FullName -Recurse -File -Filter '*.txt' } else { @($item) }
    foreach ($file in $files) {
        $result = $parse.Invoke($null, @($file.FullName))
        if ($result.IsFailure) { $failed = $true; [pscustomobject]@{file=$file.FullName; parsed=$false; error=$result.Item1} }
        else { [pscustomobject]@{file=$file.FullName; parsed=$true; error=$null} }
    }
}
if ($failed) { exit 1 }
