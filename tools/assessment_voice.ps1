# Windows PowerShell 5.1. The report is passed as a file, never as code or SSML.
param(
    [Parameter(Mandatory)][string]$InputPath,
    [Parameter(Mandatory)][string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$source = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($InputPath)
$destination = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
if ($source -eq $destination) { throw 'Voice output must differ from the input file.' }
$utf8 = [System.Text.UTF8Encoding]::new($false, $true)
$text = $utf8.GetString([IO.File]::ReadAllBytes($source)).TrimStart([char]0xfeff).Trim()
if (!$text) { throw 'The assessment has no text to speak.' }

Add-Type -AssemblyName System.Speech
$synth = [System.Speech.Synthesis.SpeechSynthesizer]::new()
try {
    $voices = $synth.GetInstalledVoices() | Where-Object {
        $_.Enabled -and $_.VoiceInfo.Culture.TwoLetterISOLanguageName -eq 'zh'
    }
    $voice = $voices | Sort-Object { $_.VoiceInfo.Culture.Name -ne 'zh-CN' } | Select-Object -First 1
    if (!$voice) { throw 'No enabled Chinese desktop speech voice is installed.' }
    $synth.SelectVoice($voice.VoiceInfo.Name)
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(
        22050, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,
        [System.Speech.AudioFormat.AudioChannel]::Mono)
    [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
    $synth.SetOutputToWaveFile($destination, $format)
    $synth.Speak($text)
    $synth.SetOutputToNull()
}
finally {
    $synth.Dispose()
}
if ([IO.FileInfo]::new($destination).Length -le 46) { throw 'No audio was synthesized.' }
