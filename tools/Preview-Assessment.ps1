# Produce a single offline page with the same report parser, script and voice as Unity.
param([string]$Python=$env:YUETU_PYTHON)
$ErrorActionPreference='Stop'
Push-Location "$PSScriptRoot/.."
try {
    if (!$Python) {
        $Python=if (Test-Path .venv/Scripts/python.exe) {'.\.venv\Scripts\python.exe'} else {'python'}
    }
    $dir=Join-Path (Get-Location).Path 'LocalData\VoicePreview'
    [void][IO.Directory]::CreateDirectory($dir)
    @'
import json
from pathlib import Path
from assessment.contracts import validate_request
from assessment.report import build_report
sample = json.loads(Path("assessment/examples/snapshot_crack_gap.json").read_text(encoding="utf-8"))
report, _ = build_report(validate_request(sample))
Path("LocalData/VoicePreview/result.json").write_text(json.dumps(report,ensure_ascii=False),encoding="utf-8")
'@ | & $Python -B -
    if ($LASTEXITCODE) { throw 'Sample assessment failed.' }
    if (!('Yuetu.Inspection.AssessmentSpeech' -as [type])) {
        Add-Type -Path @('Assets/Inspection/AssessmentRunner.cs','Assets/Inspection/AssessmentSpeech.cs')
    }
    $json = @{report_dir=$dir} | ConvertTo-Json -Compress
    $result = [Yuetu.Inspection.AssessmentCommand]::Parse($json,'',0,(Resolve-Path LocalData).Path)
    $text = [Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')
    if (!$text) { throw 'No assessment to read.' }
    $inputFile=Join-Path $dir 'narration.txt'
    $wave=Join-Path $dir 'narration.wav'
    [IO.File]::WriteAllText($inputFile,$text,[Text.UTF8Encoding]::new($false))
    & powershell.exe -NoProfile -NonInteractive -File "$PSScriptRoot/assessment_voice.ps1" -InputPath $inputFile -OutputPath $wave
    if ($LASTEXITCODE) { throw 'Voice synthesis failed.' }
    $audio=[IO.File]::ReadAllBytes($wave)
    $samples=[Yuetu.Inspection.AssessmentSpeech]::Decode($audio)
    $frames=for ($i=0;$i -lt $samples.Length;$i+=882) {
        [Yuetu.Inspection.AssessmentSpeech]::Mouth($samples,$i)
    }
    if (($frames | Measure-Object -Maximum).Maximum -lt 2) { throw 'Voice appears silent.' }
    $atlas=[IO.File]::ReadAllBytes((Resolve-Path 'Assets/Resources/AssessmentPresenter.png').Path)
    $page=[IO.File]::ReadAllText("$PSScriptRoot/avatar/preview.html")
    $page=$page.Replace('SPEECH_TEXT',[Net.WebUtility]::HtmlEncode($text)).Replace('MOUTH_FRAMES',($frames -join ''))
    $page=$page.Replace('AVATAR_DATA',[Convert]::ToBase64String($atlas)).Replace('AUDIO_DATA',[Convert]::ToBase64String($audio))
    $preview=Join-Path $dir 'index.html'
    [IO.File]::WriteAllText($preview,$page,[Text.UTF8Encoding]::new($false))
    Write-Output $text
    Write-Output $preview
}
finally { Pop-Location }
