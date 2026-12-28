param(
    [ValidateSet('Demo','Joint3','Reference','Random30','RandomDemo','Probe','EditMode')]
    [string]$Mode='Demo',
    [string]$Editor='E:\unity\Editors\6000.7.1f1\Editor\Unity.exe',
    [int]$Seed=82631,
    [ValidateRange(4,20)][int]$Count=12,
    [switch]$AgvMock,
    [ValidateSet('Gateway','Sim','Stand')][string]$AgvMode='Gateway'
)
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (!(Test-Path -LiteralPath $Editor)) {throw 'Pass -Editor with the Unity 6000.7.1f1 executable path.'}
if (Test-Path -LiteralPath "$root\Temp\UnityLockfile") {throw 'Close the editor for this copy first.'}
if ($Seed -lt 1) {throw 'Seed must be positive.'}
$logs=Join-Path $root 'LocalData\MergeChecks'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$interactive=$Mode -in 'Demo','RandomDemo'
$month=$Mode -in 'Reference','Probe','Random30','RandomDemo'
if($Mode -in 'RandomDemo','Random30'){
    foreach($side in 1,2){
        foreach($i in 0..96){
            if(!(Test-Path -LiteralPath "$root\LocalData\WallReference\2-$side-$i.png")){
                throw 'Run -Mode Reference with these camera settings first.'
            }
        }
    }
}
$options=@('-projectPath', ('"'+$root+'"'))
if ($AgvMock) { $options+='-agvMock' }
if ($AgvMode -eq 'Sim') { $options+='-agvSim' }
if ($AgvMode -eq 'Stand') {
    if (!$interactive -or $AgvMock -or !$env:YUETU_AGV_HOST) { throw 'Use Start-Patrol.ps1 -Mode Stand.' }
    $options+='-agvStand'
}
if (!$interactive){ $options+='-batchmode' }
if ($Mode -eq 'EditMode'){
    $options+=@('-runTests','-testPlatform','EditMode','-testResults',('"'+$logs+'\EditMode.xml"'))
}else{
    $options+='-executeMethod'
    if ($interactive){$options+='ReplaySetup.Launch'}
    else{$options+=@('ReplaySetup.CheckPlayback','-checkUnified')}
    $options+='-jointV2'
    if ($month){$options+=@('-long30','-soak30','-randomMonth','-scenarioSeed',$Seed,'-defectCount',$Count)}
    if ($Mode -eq 'Reference'){$options+='-referenceOnly'}
    if ($Mode -eq 'Probe'){$options+='-randomProbe'}
}
$log=Join-Path $logs ("$Mode-$Seed-$Count-"+(Get-Date -Format yyyyMMdd-HHmmss)+'.log')
$options+=@('-logFile',('"'+$log+'"'))
Write-Output $log
if($interactive){
    Start-Process -FilePath $Editor -ArgumentList $options
}else{
    $job=Start-Process -WindowStyle Hidden -PassThru -FilePath $Editor -ArgumentList $options
    $job.WaitForExit()
    if ($job.ExitCode -ne 0){throw "Unity exit $($job.ExitCode), see $log"}
    if ($Mode -eq 'Joint3' -and !(Select-String -LiteralPath $log -Pattern '^UNIFIED_ABC_OK ' -Quiet)){throw 'Missing joint result'}
    if ($Mode -eq 'Random30' -and !(Select-String -LiteralPath $log -Pattern '^RANDOM30_COMPLETE ' -Quiet)){throw 'Missing monthly result'}
    if ($Mode -in 'Reference','Probe' -and !(Select-String -LiteralPath $log -Pattern '^RANDOM_CAPTURE_OK ' -Quiet)){throw 'Missing capture result'}
}
