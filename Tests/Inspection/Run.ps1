$ErrorActionPreference = "Stop"
$exe = Join-Path ([IO.Path]::GetTempPath()) ("Inspection-" + [guid]::NewGuid() + ".exe")
Push-Location "$PSScriptRoot/../.."
try {
    & "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo "/out:$exe" Assets\Inspection\Trip.cs Assets\Inspection\Archive.cs Assets\Inspection\Report.cs Tests\Inspection\Check.cs
    if ($LASTEXITCODE) { throw "Compilation failed" }
    & $exe
    if ($LASTEXITCODE) { throw "Checks failed" }
} finally {
    Pop-Location
    if (Test-Path -LiteralPath $exe) { Remove-Item -LiteralPath $exe }
}
