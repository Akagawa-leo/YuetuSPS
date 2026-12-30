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
    if (!$text.Contains('正590.3毫米') -or $text -notmatch '不可比' -or $text -notmatch '标定版本未记录' -or
        $text -notmatch '复拍' -or $text -match 'private') { throw 'Unsafe narration' }
    $result.Status='needs_review'
    $result.Summary='面积 -3.2 cm²（仅原始差值，不可比，不判趋势）'
    $wet=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'seepage')
    if ($wet -notmatch '渗漏研判需要人工复核' -or !$wet.Contains('负3.2平方厘米')) { throw 'Water narration' }
    $result.Summary='面积 -3.2 cm2（仅原始差值，未配置容差，不判趋势）'
    $result.Reason='覆盖不完整（partial）或存在断段/遮挡，不给出确定变化。'
    $gap=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'water')
    if (!$gap.Contains('负3.2平方厘米') -or !$gap.Contains('不能据此判断变化趋势') -or
        !$gap.Contains('覆盖不完整或存在断段或遮挡，不给出确定变化')) { throw 'Coverage gap lost' }
    $result.Summary='仅显示记录值的算术原始差值；误差阈值/夹具比较条件未配置，不判定增长或稳定。'
    $result.Reason='任务状态为 queued/running，尚未完成巡检。'
    $pending=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')
    if (!$pending.Contains('不判定增长或稳定') -or !$pending.Contains('排队或执行中，尚未完成巡检') -or
        $pending -match 'queued|running|/') { throw 'Task or comparison guard lost' }
    $result.Summary='该趋势仅在显式测试夹具与已配置容差/标定条件下计算，不代表工程标定或正式结论。'
    $result.Reason='任务未执行/失败/状态未知，不能写未检出。'
    $fixture=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')
    if (!$fixture.Contains('不代表工程标定或正式结论') -or !$fixture.Contains('不能写未检出')) { throw 'Fixture guard lost' }
    $result.Status='complete'
    $result.Summary='长 增长（1000 → 1012 mm，仅测试夹具配置容差）'
    $result.Reason=''
    $trend=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')
    if (!$trend.Contains('1000到1012毫米') -or !$trend.Contains('仅适用于测试样例设置的容差')) { throw 'Trend guard lost' }
    $result.Status='partial'
    $result.Summary='面积 -3.2 cm2（仅原始差值，未配置容差，不判趋势）'
    $result.Reason='area 仅能显示原始差值：误差容差、标定与夹具比较条件未配置。'
    $limit=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'seepage')
    if ($limit -match '[a-zA-Z]' -or !$limit.Contains('面积只能显示原始差值') -or
        !$limit.Contains('负3.2平方厘米') -or !$limit.Contains('不能据此判断变化趋势')) {
        throw 'Water tolerance or signed area was not spoken correctly.'
    }
    $result.Reason='档案关联检查未通过（wall_mismatch、camera_mismatch），已暂停自动比较。'
    $conflict=[Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')
    if ($conflict -match '[a-zA-Z]' -or !$conflict.Contains('墙面不一致、相机不一致，已暂停自动比较')) {
        throw 'Association explanation contains internal codes or lost a limitation.'
    }
    $result.Summary=''
    foreach ($unsafe in @('存在断段/遮挡，详见 C:\local\report.json', '任务状态为 queued/running /tmp/log',
        'https://example.invalid', 'API_KEY=private', 'Traceback (most recent call last)', 'InvalidOperationException')) {
        $result.Reason=$unsafe
        if ([Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')) { throw 'Diagnostic narrated' }
    }
    Write-Output 'PASS report wording with slashes, decimal units and diagnostic suppression.'
    $result.Reason='任务状态为 queued/running，尚未完成巡检。'
    $result.Success=$false
    if ([Yuetu.Inspection.AssessmentSpeech]::Script($result,'crack')) { throw 'Failure narrated' }
    $recording=[Yuetu.Inspection.AssessmentSpeech]::Synthesize($project,$text,[Threading.CancellationToken]::None)
    $pcm=$recording.Samples
    $mouths=for ($i=0;$i -lt $pcm.Length;$i+=882) { [Yuetu.Inspection.AssessmentSpeech]::Mouth($pcm,$i) }
    if ($mouths -notcontains 0 -or ($mouths | Measure-Object -Maximum).Maximum -lt 2) { throw 'No mouth motion' }
    Write-Output 'PASS partial, review, failure, units, C# synthesis and mouth movement.'
    if ([Yuetu.Inspection.AssessmentSpeech]::HasNeuralVoice($project)) {
        $token=[Threading.CancellationToken]::None
        $sample='请注意，这次渗漏研判需要人工复核。'
        $warm=[Yuetu.Inspection.AssessmentSpeech]::Synthesize($project,$sample,'warm',$token)
        $steady=[Yuetu.Inspection.AssessmentSpeech]::Synthesize($project,$sample,'steady',$token)
        if ($warm.Voice -ne 'warm' -or $steady.Voice -ne 'steady' -or
            $warm.Text -ne $steady.Text -or [Collections.StructuralComparisons]::StructuralEqualityComparer.Equals($warm.Wave,$steady.Wave)) {
            throw 'Expected two distinct local voices reading the same report.'
        }
        [void][IO.Directory]::CreateDirectory("$work/tools")
        Copy-Item -LiteralPath $scriptPath -Destination "$work/tools/assessment_voice.ps1"
        $fallback=[Yuetu.Inspection.AssessmentSpeech]::Synthesize($work,$sample,'warm',$token)
        if ($fallback.Voice -ne 'system') { throw 'Expected the system voice when the model is absent.' }
        Write-Output 'PASS warm and steady offline voices and Windows fallback.'
    }
}
finally {
    if ([IO.Directory]::Exists("$work/tools")) {
        [IO.File]::Delete("$work/tools/assessment_voice.ps1")
        [IO.Directory]::Delete("$work/tools")
    }
    foreach ($file in @($source, $wave)) {
        if ([IO.File]::Exists($file)) { [IO.File]::Delete($file) }
    }
    [IO.Directory]::Delete($work)
}
