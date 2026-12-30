# Produce a single offline page with the same report parser, script and voice as Unity.
param([string]$Python=$env:YUETU_PYTHON,
      [ValidateSet('warm','steady','system')][string]$Voice,
      [string]$Snapshot="$PSScriptRoot/../assessment/examples/snapshot_crack_gap.json")
$ErrorActionPreference='Stop'
$Snapshot=(Resolve-Path -LiteralPath $Snapshot).Path
$previousPython=$env:YUETU_PYTHON
Push-Location "$PSScriptRoot/.."
try {
    if (!$Python) {
        $Python=if (Test-Path .venv/Scripts/python.exe) {'.\.venv\Scripts\python.exe'} else {'python'}
    }
    $env:YUETU_PYTHON=(Get-Command $Python -CommandType Application -ErrorAction Stop).Source
    $dir=Join-Path (Get-Location).Path 'LocalData\VoicePreview'
    [void][IO.Directory]::CreateDirectory($dir)
    $category = @'
import json, sys
from pathlib import Path
from assessment.contracts import validate_request
from assessment.report import build_report
sample = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
report, _ = build_report(validate_request(sample))
Path("LocalData/VoicePreview/result.json").write_text(json.dumps(report,ensure_ascii=False),encoding="utf-8")
groups = {fact["category_group"] for fact in report["observed_facts"]}
print(groups.pop() if len(groups) == 1 else "unknown")
'@ | & $Python -B - $Snapshot
    if ($LASTEXITCODE) { throw 'Sample assessment failed.' }
    if (!('Yuetu.Inspection.AssessmentSpeech' -as [type])) {
        Add-Type -Path @('Assets/Inspection/AssessmentRunner.cs','Assets/Inspection/AssessmentSpeech.cs')
    }
    $json = @{report_dir=$dir} | ConvertTo-Json -Compress
    $result = [Yuetu.Inspection.AssessmentCommand]::Parse($json,'',0,(Resolve-Path LocalData).Path)
    $text = [Yuetu.Inspection.AssessmentSpeech]::Script($result,$category)
    if (!$text) { throw 'No assessment to read.' }
    $inputFile=Join-Path $dir 'narration.txt'
    $wave=Join-Path $dir 'narration.wav'
    [IO.File]::WriteAllText($inputFile,$text,[Text.UTF8Encoding]::new($false))
    $project=(Get-Location).Path
    if (!$Voice) { $Voice=[Yuetu.Inspection.AssessmentSpeech]::PreferredVoice() }
    $recording=[Yuetu.Inspection.AssessmentSpeech]::Synthesize($project,$text,$Voice,[Threading.CancellationToken]::None)
    Write-Output ("Voice: " + $recording.Voice)
    if ($recording.Voice -ne $Voice) { Write-Warning 'Using Windows speech. Choose 6 in Start-Patrol.cmd to set up the offline voices.' }
    [IO.File]::WriteAllBytes($wave,$recording.Wave)
    $preview=$recording.SavePage($project,$true)
    Write-Output $text
    Write-Output $preview
}
finally { $env:YUETU_PYTHON=$previousPython; Pop-Location }
