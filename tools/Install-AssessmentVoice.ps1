# Run once from the launcher. The speech path itself never downloads anything.
param([string]$Archive)
$ErrorActionPreference='Stop'
$model='kokoro-int8-multi-lang-v1_1'
$url="https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$model.tar.bz2"
$digest='6EA79A9E7384721688B715D0FD4075A057559CA98E82B17760EAD993918C777C'
$folder=Join-Path $PSScriptRoot '..\LocalData\AssessmentVoice'
$files=@('tokens.txt','lexicon-zh.txt','voices.bin','model.int8.onnx','LICENSE','README.md')
$members=@($files | ForEach-Object { "$model/$_" })
[void][IO.Directory]::CreateDirectory($folder)
if (!$Archive -and !($members | Where-Object {!(Test-Path -LiteralPath (Join-Path $folder $_) -PathType Leaf)})) {
    Write-Output 'Offline Mandarin voices are already installed.'
    return
}
$temp=Join-Path $folder ("voice-"+[Guid]::NewGuid().ToString('N')+'.tar.bz2')
try {
    if (!$Archive) {
        Write-Output 'Downloading Kokoro v1.1 Chinese voices from k2-fsa (147 MB)...'
        & curl.exe --fail --location --retry 2 --connect-timeout 15 --max-time 600 --output $temp $url
        if ($LASTEXITCODE) { throw "Download failed. You can also use -Archive with $url" }
        $Archive=$temp
    }
    if ((Get-FileHash -LiteralPath $Archive -Algorithm SHA256).Hash -ne $digest) {
        throw 'Voice model checksum mismatch. The archive has not been installed.'
    }
    & tar.exe -xf $Archive -C $folder @members
    if ($LASTEXITCODE) { throw 'Could not unpack the offline Mandarin voices.' }
    Write-Output 'Installed warm and steady Mandarin voices.'
}
finally {
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
}
