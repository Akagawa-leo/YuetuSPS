$ErrorActionPreference = 'Stop'
$scriptPath = Join-Path $PSScriptRoot '..\..\tools\assessment_voice.ps1'
$work = Join-Path ([IO.Path]::GetTempPath()) ('语音 测试-' + [guid]::NewGuid().ToString('N'))
$source = Join-Path $work '中文研判.txt'
$wave = Join-Path $work '汇报.wav'
[void][IO.Directory]::CreateDirectory($work)
try {
    [IO.File]::WriteAllText($source, '两期覆盖范围不可比，暂不判断变化趋势。', [Text.UTF8Encoding]::new($false))
    & powershell.exe -NoProfile -NonInteractive -File $scriptPath -InputPath $source -OutputPath $wave
    if ($LASTEXITCODE) { throw 'Voice synthesis failed.' }
    $bytes = [IO.File]::ReadAllBytes($wave)
    $ascii = [Text.Encoding]::ASCII
    if ($ascii.GetString($bytes, 0, 4) -ne 'RIFF' -or
        $ascii.GetString($bytes, 8, 8) -ne 'WAVEfmt ' -or
        [BitConverter]::ToUInt16($bytes, 20) -ne 1 -or
        [BitConverter]::ToUInt16($bytes, 22) -ne 1 -or
        [BitConverter]::ToUInt32($bytes, 24) -ne 22050 -or
        [BitConverter]::ToUInt16($bytes, 34) -ne 16) {
        throw 'Expected PCM, mono, 22050 Hz, 16 bits.'
    }
    $data = 20 + [BitConverter]::ToUInt32($bytes, 16)
    $size = [BitConverter]::ToUInt32($bytes, $data + 4)
    if ($ascii.GetString($bytes, $data, 4) -ne 'data' -or $size -lt 22050 -or
        $size + $data + 8 -ne $bytes.Length) { throw 'Missing or truncated WAV data.' }
    $audible = $false
    for ($i = $data + 8; $i -lt $bytes.Length; $i += 2) {
        if ([Math]::Abs([int][BitConverter]::ToInt16($bytes, $i)) -gt 128) {
            $audible = $true
            break
        }
    }
    if (!$audible) { throw 'No speech samples above silence.' }
    Write-Output 'PASS Chinese voice, Unicode paths and non-silent PCM.'
    $project=(Resolve-Path "$PSScriptRoot/../..").Path
    if (!('Yuetu.Inspection.AssessmentSpeech' -as [type])) {
        Add-Type -Path @("$project/Assets/Inspection/AssessmentRunner.cs","$project/Assets/Inspection/AssessmentSpeech.cs")
    }
    $result=[Yuetu.Inspection.AssessmentResult]::new()
    $result.Success=$true
    $result.Status='partial'
    $result.Summary='长 +590.3 mm（仅原始差值，不可比，不判趋势）'
    $result.Reason='标定版本未记录（null/unknown），不判增长或稳定。'
    $result.Message='API_KEY=private'
    $result.ReviewActions.Add('在完整覆盖条件下复拍。')
    $text=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')
    if ($text -notmatch '正590.3毫米' -or $text -notmatch '不可比' -or $text -notmatch '标定版本未记录' -or
        $text -notmatch '复拍' -or $text -match 'private') { throw 'Unsafe narration' }
    $result.Status='needs_review'
    $result.Summary='面积 -3.2 cm²（仅原始差值，不可比，不判趋势）'
    $wet=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'seepage')
    if ($wet -notmatch '渗漏研判需要人工复核' -or $wet -notmatch '负3.2平方厘米') { throw 'Water narration' }
    $result.Success=$false
    if ([Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')) { throw 'Failure narrated' }
    $pcm=[Yuetu.Inspection.AssessmentSpeech]::Synthesize($project,$text,[Threading.CancellationToken]::None)
    $mouths=for ($i=0;$i -lt $pcm.Length;$i+=882) { [Yuetu.Inspection.AssessmentSpeech]::Mouth($pcm,$i) }
    if ($mouths -notcontains 0 -or ($mouths | Measure-Object -Maximum).Maximum -lt 2) { throw 'No mouth motion' }
    Write-Output 'PASS partial, review, failure, units, C# synthesis and mouth movement.'
}
finally {
    foreach ($file in @($source, $wave)) {
        if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) }
    }
    [IO.Directory]::Delete($work)
}
