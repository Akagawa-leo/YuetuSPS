param(
    [ValidateSet('Sim','Stand','Gateway','Check','VoicePreview')][string]$Mode='Sim',
    [string]$Editor=$env:UNITY_EDITOR,
    [string]$Python=$env:YUETU_PYTHON,
    [string]$VehicleHost,
    [switch]$Setup
)
$ErrorActionPreference='Stop'
$oldPython=$env:YUETU_PYTHON
$oldHost=$env:YUETU_AGV_HOST
Push-Location $PSScriptRoot
try {
    $venv=Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (!$Python -and (Test-Path -LiteralPath $venv)) { $Python=$venv }
    if (!$Python) {
        $Python=if(Get-Command py.exe -ErrorAction SilentlyContinue) { & py.exe -3 -c 'import sys;print(sys.executable)' } else { 'python.exe' }
    }
    if (!$Python) { throw 'Pass -Python with a 64-bit Python 3.12 executable.' }
    $Python=(Get-Command $Python -CommandType Application -ErrorAction Stop).Source
    & $Python -c 'import sys;sys.exit(0 if sys.maxsize>2**32 and sys.version_info>=(3,10) else 1)'
    if ($LASTEXITCODE) { throw 'Use 64-bit Python 3.10+ via -Python.' }
    if ($Setup) {
        if (!(Test-Path -LiteralPath $venv)) {
            & $Python -m venv .venv
            if ($LASTEXITCODE) { throw 'Cannot create .venv' }
        }
        $Python=$venv
        if ($Mode -eq 'VoicePreview') {
            & $Python -m pip install 'numpy>=1.26' 'onnxruntime>=1.22' 'Pillow>=10.0' 'imageio-ffmpeg>=0.5.1'
        } else {
            & $Python -m pip install -r Detection/requirements.txt
        }
        if ($LASTEXITCODE) { throw 'Dependency install failed.' }
        # Only the optional full VRM renderer needs Node. Without it, video
        # production stays offline using the included patrol mouth poses.
        if ((Get-Command npm.cmd -ErrorAction SilentlyContinue) -and
            !(Test-Path -LiteralPath './LocalData/AssessmentAvatar/node_modules/playwright-core/package.json')) {
            & npm.cmd install --prefix ./LocalData/AssessmentAvatar --no-save --ignore-scripts --no-audit --no-fund --fetch-retries=1 playwright-core
            if ($LASTEXITCODE) { Write-Warning 'Using the offline patrol portrait for video playback.' }
        }
    }
    $env:YUETU_PYTHON=$Python
    if ($Mode -eq 'VoicePreview') {
        if ($Setup) { & ./tools/Install-AssessmentVoice.ps1 }
        & ./tools/Preview-Assessment.ps1 -Python $Python
        Invoke-Item -LiteralPath './LocalData/VoicePreview/index.html'
        return
    }
    if ($Mode -eq 'Check') {
        & $Python -B Tests/Inspection/test_agv_link.py -v
        if ($LASTEXITCODE) { throw 'AGV checks failed.' }
        & ./Tests/Inspection/Run.ps1
        return
    }
    & $Python -B -c 'import cv2,numpy,onnxruntime;assert cv2.ml and tuple(map(int,onnxruntime.__version__.split(chr(46))[:2]))>=(1,22)'
    if ($LASTEXITCODE) { throw 'Run ./Start-Patrol.ps1 -Setup to install the project dependencies.' }
    & $Python -B -c 'import PIL,imageio_ffmpeg'
    if ($LASTEXITCODE) { Write-Warning 'Video dependencies missing. Use setup option 4 to enable automatic patrol videos.' }
    $version=((Get-Content ProjectSettings/ProjectVersion.txt -First 1) -split ' ')[-1]
    if (!$Editor) {
        $Editor=@("$env:ProgramFiles\Unity\Hub\Editor\$version\Editor\Unity.exe",
                  "D:\Unity\Hub\Editor\$version\Editor\Unity.exe",
                  "E:\unity\Editors\$version\Editor\Unity.exe") |
            Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    }
    if (!$Editor) { $Editor=(Read-Host "Unity $version executable path").Trim('"') }
    if (!(Test-Path -LiteralPath $Editor -PathType Leaf)) { throw "Unity $version not found. Pass -Editor." }
    if ($Mode -eq 'Stand') {
        $file=Join-Path $PSScriptRoot 'LocalData\agv-host.txt'
        if (!$VehicleHost -and (Test-Path -LiteralPath $file)) {
            $VehicleHost=(Get-Content -LiteralPath $file -Raw).Trim()
        }
        if (!$VehicleHost) { $VehicleHost=Read-Host 'Vehicle private IPv4 address (wheel stand only)' }
        $env:YUETU_AGV_HOST=$VehicleHost
        & $Python -B -c 'import sys;from tools.agv_link import stand_host;print(stand_host(sys.argv[1]))' $VehicleHost
        if ($LASTEXITCODE) { throw 'Enter only the private IPv4 address, without http:// or /prod-api.' }
        Write-Host 'Wheel stand only. No legacy proximity sensor interlock. Check independent emergency stop.'
    }
    & ./tools/Stage1.ps1 -Mode Demo -Editor $Editor -AgvMode $Mode
}
finally {
    $env:YUETU_PYTHON=$oldPython
    $env:YUETU_AGV_HOST=$oldHost
    Pop-Location
}
