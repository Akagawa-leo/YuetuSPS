param(
    [ValidateSet('Demo','Joint3','Reference','Recheck5','Mixed5','Mixed15','Random15','Random30','RandomDemo','Probe','EditMode','PerfReview','Perf5')]
    [string]$Mode='Demo',
    [string]$Editor='E:\unity\Editors\6000.7.1f1\Editor\Unity.exe',
    [int]$Seed=82631,
    [ValidateRange(4,20)][int]$Count=12,
    [ValidateRange(0,30)][int]$Days=0,
    [switch]$Late15,
    [string]$RunFolder
)
$ErrorActionPreference='Stop'
$root=(Resolve-Path (Join-Path $PSScriptRoot '..')).Path
if (!(Test-Path -LiteralPath $Editor)) {throw 'Pass -Editor with the Unity 6000.7.1f1 executable path.'}
if (Test-Path -LiteralPath "$root\Temp\UnityLockfile") {throw 'Close the editor for this copy first.'}
if ($Seed -lt 1) {throw 'Seed must be positive.'}
$logs=Join-Path $root 'LocalData\MergeChecks'
$logLabel="$Mode-$Seed-$Count"
if($Mode -eq 'Perf5'){
    $logs=Join-Path $root 'LocalData\Perf\MergeChecks'
    $logLabel="Mixed5-$Seed-$Count"
}
if($Mode -eq 'PerfReview'){
    $logs=Join-Path $root 'LocalData\Perf'
    $logLabel='Fusion'
}
New-Item -ItemType Directory -Force -Path $logs | Out-Null
$interactive=$Mode -in 'Demo','RandomDemo'
$month=$Mode -in 'Reference','Probe','Perf5','Recheck5','Mixed5','Mixed15','Random15','Random30','RandomDemo'
if($Mode -in 'RandomDemo','Perf5','Mixed5','Mixed15','Random15','Random30'){
    foreach($side in 1,2){
        foreach($i in 0..96){
            if(!(Test-Path -LiteralPath "$root\LocalData\WallReference\2-$side-$i.png")){
                throw 'Run -Mode Reference with these camera settings first.'
            }
        }
    }
}
if ($Late15 -and ($Mode -ne 'Random15' -or !$RunFolder -or $Days -notin 0,30)){throw 'Late15 requires Random15, an isolated RunFolder and a 30-day evolution horizon'}
$options=@('-projectPath', ('"'+$root+'"'))
if (!$interactive -and $Mode -ne 'PerfReview'){ $options+='-batchmode' }
if ($Mode -eq 'EditMode'){
    $options+=@('-runTests','-testPlatform','EditMode','-testResults',('"'+$logs+'\EditMode.xml"'))
}else{
    $options+='-executeMethod'
    if ($Mode -eq 'PerfReview'){$options+=@('PerfReview.Run','-perfReview')}
    elseif ($interactive){$options+='ReplaySetup.Launch'}
    else{$options+=@('ReplaySetup.CheckPlayback','-checkUnified')}
    $options+='-jointV2'
    if ($Days -ge 1 -and $Days -le 30){$options+=@('-days',$Days)}
    if ($month){$options+=@('-long30','-soak30','-randomMonth','-scenarioSeed',$Seed,'-defectCount',$Count)}
    if ($Mode -eq 'Perf5'){$options+='-perfValidation'}
    if ($Mode -in 'Mixed5','Perf5','Recheck5'){$options+='-mixedFive'}
    if ($Mode -eq 'Random15'){$options+='-randomFifteen'}
    if ($Late15){$options+='-late15'}
    if ($Mode -eq 'Mixed15'){$options+='-mixedFifteen'}
    if ($Mode -eq 'Recheck5'){$options+='-rebuildReports'}
    if ($Mode -eq 'Reference'){$options+='-referenceOnly'}
    if ($Mode -eq 'Probe'){$options+='-randomProbe'}
}
$log=Join-Path $logs ("$logLabel-"+(Get-Date -Format yyyyMMdd-HHmmss)+'.log')
if ($RunFolder) {
    if ($Mode -notin 'Mixed5','Mixed15','Random15','Random30') {throw 'RunFolder requires Mixed5, Mixed15, Random15 or Random30'}
    if ($RunFolder -notmatch '^[A-Za-z0-9_-]+$') {throw 'Use a single folder name under LocalData'}
    $destination=Join-Path $root "LocalData\$RunFolder\$logLabel"
    $log="$destination.log"
    if ((Test-Path -LiteralPath $destination) -or (Test-Path -LiteralPath $log)) {throw 'Run exists. Choose another RunFolder.'}
    New-Item -ItemType Directory -Path $destination | Out-Null
    $options+=@('-patrolRoot',('"'+$destination+'"'))
}
$options+=@('-logFile',('"'+$log+'"'))
Write-Output $log
if($interactive){
    Start-Process -FilePath $Editor -ArgumentList $options
}else{
    $job=Start-Process -WindowStyle Hidden -PassThru -FilePath $Editor -ArgumentList $options
    $job.WaitForExit()
    if ($job.ExitCode -ne 0){throw "Unity exit $($job.ExitCode), see $log"}
    if ($Mode -eq 'Joint3' -and !(Select-String -LiteralPath $log -Pattern '^UNIFIED_ABC_OK ' -Quiet)){throw 'Missing joint result'}
    if ($Mode -eq 'Recheck5' -and !(Select-String -LiteralPath $log -Pattern '^MIXED_RECHECK_OK ' -Quiet)){throw 'Missing recheck result'}
    if ($Mode -eq 'PerfReview' -and !(Select-String -LiteralPath $log -Pattern '^PERF_RESULT ' -Quiet)){throw 'Missing performance result'}
    if ($Mode -in 'Mixed5','Perf5' -and !(Select-String -LiteralPath $log -Pattern '^MIXED5_COMPLETE ' -Quiet)){throw 'Missing five-day result'}
    if ($Mode -eq 'Random15' -and !(Select-String -LiteralPath $log -Pattern '^RANDOM15_COMPLETE ' -Quiet)){throw 'Missing 15-patrol result'}
    if ($Mode -eq 'Random30' -and !(Select-String -LiteralPath $log -Pattern '^RANDOM30_COMPLETE ' -Quiet)){throw 'Missing monthly result'}
    if ($Mode -eq 'Mixed15' -and !(Select-String -LiteralPath $log -Pattern '^MIXED15_COMPLETE ' -Quiet)){throw 'Missing 15-patrol result'}
    if ($Mode -in 'Reference','Probe' -and !(Select-String -LiteralPath $log -Pattern '^RANDOM_CAPTURE_OK ' -Quiet)){throw 'Missing capture result'}
}
