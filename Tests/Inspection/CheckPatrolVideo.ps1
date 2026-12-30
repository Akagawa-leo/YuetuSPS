$ErrorActionPreference = 'Stop'
$project = (Resolve-Path "$PSScriptRoot/../..").Path
if (!('Yuetu.Inspection.PatrolVideoRunner' -as [type])) {
    Add-Type -Path @("$project/Assets/Inspection/AssessmentRunner.cs", "$project/Assets/Inspection/PatrolVideoRunner.cs")
}
$local = [IO.Directory]::CreateDirectory((Join-Path $project 'LocalData')).FullName
$work = Join-Path $local ("视频 测试-" + [guid]::NewGuid().ToString('N'))
$root = Join-Path $work '巡检 记录'
$out = Join-Path $work 'LocalData/PatrolVideos'
$previous = $env:YUETU_PYTHON
$env:YUETU_PYTHON = [Yuetu.Inspection.AssessmentCommand]::ResolvePython($project, $env:OS -eq 'Windows_NT')
if (!$env:YUETU_PYTHON) { throw 'Python is required.' }

function Wait-PatrolVideoStatus($Runner, $Expected) {
    $deadline = [DateTime]::UtcNow.AddSeconds(10)
    do {
        $state = $Runner.ReadStatus()
        if ($state.State -eq $Expected) { return $state }
        Start-Sleep -Milliseconds 20
    } while ([DateTime]::UtcNow -lt $deadline)
    throw "Expected $Expected, received $($state.State) $($state.Message)"
}

try {
    [void][IO.Directory]::CreateDirectory("$root/tasks")
    [void][IO.Directory]::CreateDirectory("$out/T1")
    $entry = @'
import json, os, pathlib, sys, time

project = pathlib.Path.cwd()
assert sys.dont_write_bytecode and sys.flags.utf8_mode
assert sys.argv[1:] == ["patrol", "--root", str(project/"巡检 记录"), "--task-id", "T1",
                        "--out", str(project/"LocalData"/"PatrolVideos")]
out = project/"LocalData"/"PatrolVideos"/"T1"
def publish(phase, value):
    tmp = out/"status.tmp"
    tmp.write_text(json.dumps(dict(status=phase, task_id="T1", progress=value,
                                    pid=os.getpid(), message="中文进度")), encoding="utf-8")
    tmp.replace(out/"status.json")

if (out/"inspection_report.mp4").exists():
    time.sleep(0.3)
publish("running", 57)
time.sleep(0.75)
(out/"inspection_report.mp4").write_bytes(b"test-only")
publish("completed", 100)
'@
    [IO.File]::WriteAllText("$work/inspection_video.py", $entry)
    $unsafe = $false
    try { [void][Yuetu.Inspection.PatrolVideoRunner]::new($work, $root, 'T/../other') }
    catch { $unsafe = $true }
    if (!$unsafe) { throw 'Unsafe task ID accepted.' }
    $job = [Yuetu.Inspection.PatrolVideoRunner]::new($work, $root, 'T1')
    if ($job.ReadStatus().State -ne 'missing') { throw 'Unsubmitted task marked as running.' }
    [void]$job.Start()
    $failure = Wait-PatrolVideoStatus $job 'failed'
    if ($failure.Message -notmatch '巡检记录') { throw 'Started before task commit.' }
    [IO.File]::WriteAllText("$root/tasks/T1.json", '{}')
    [IO.File]::WriteAllText("$out/T1/status.json", '{"status":"failed","message":"前次失败"}')
    if (!$job.Start() -or $job.Start()) { throw 'Retry was rejected or a duplicate was accepted.' }
    $live = Wait-PatrolVideoStatus $job 'running'
    if ($live.Progress -ne 57 -or $live.Message -ne '中文进度') { throw 'Progress or Unicode message lost.' }
    $restored = [Yuetu.Inspection.PatrolVideoRunner]::new($work, $root, 'T1')
    if (!$restored.ReadStatus().Busy -or $restored.Start()) { throw 'Lost active task after restart.' }
    $done = Wait-PatrolVideoStatus $restored 'completed'
    if (!$done.VideoPath -or !(Test-Path -LiteralPath $done.VideoPath) -or $restored.Start()) {
        throw 'Missing playback or repeated rendering.'
    }
    if ($done.PlaybackPath -ne $done.VideoPath) { throw 'MP4 fallback failed.' }
    [IO.File]::WriteAllText("$out/T1/index.html", '<!DOCTYPE html>')
    if ([IO.Path]::GetFileName($done.PlaybackPath) -ne 'index.html') { throw 'Report page not preferred.' }
    if (!$restored.Start($true) -or !$restored.ReadStatus().Busy -or $restored.Start($true)) {
        throw 'Refresh did not mask stale completion or allowed duplicate rendering.'
    }
    [void](Wait-PatrolVideoStatus $restored 'running')
    [void](Wait-PatrolVideoStatus $restored 'completed')
    [IO.File]::WriteAllBytes($done.VideoPath, [byte[]]@())
    if ($restored.ReadStatus().State -ne 'failed') { throw 'Empty MP4 accepted.' }
    [IO.File]::WriteAllText("$out/T1/status.json", '{"status":"running","pid":-1}')
    if ($restored.ReadStatus().State -ne 'failed') { throw 'Abandoned process cannot be retried.' }
    [IO.File]::WriteAllText("$out/T1/status.json", '{"status":"queued","task_id":"T2"}')
    if ($restored.ReadStatus().State -ne 'failed') { throw 'Incorrect task accepted.' }
    Write-Output 'PASS patrol video launch, committed records, retry, status polling, restart and MP4 checks.'
}
finally {
    $env:YUETU_PYTHON = $previous
    if ((Test-Path -LiteralPath $work) -and [IO.Path]::GetDirectoryName((Resolve-Path -LiteralPath $work).Path) -eq $local) {
        Remove-Item -LiteralPath $work -Recurse -Force
    }
}
