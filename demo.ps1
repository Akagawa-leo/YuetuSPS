param([switch]$Rebuild)
$ErrorActionPreference = 'Stop'
$backend = Join-Path $PSScriptRoot 'backend'
$frontend = Join-Path $PSScriptRoot 'frontend'
$run = Join-Path $backend 'data'
$jar = 'target/agv-inspection-backend-1.0.0.jar'
foreach ($port in @(8088, 5173)) {
    if ([Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port -contains $port) {
        throw "Port $port is busy."
    }
}
New-Item -ItemType Directory -Path $run -Force | Out-Null
Push-Location $backend
try {
    if ($Rebuild -or !(Test-Path -LiteralPath $jar)) {
        & mvn.cmd -B -ntp package
        if ($LASTEXITCODE) { throw 'Backend build failed.' }
    }
    Set-Location -LiteralPath $frontend
    if ($Rebuild -or !(Test-Path -LiteralPath 'node_modules/vite/bin/vite.js')) {
        & npm.cmd ci --no-audit --no-fund
        if ($LASTEXITCODE) { throw 'Frontend installation failed.' }
    }
    $options = @('-Dfile.encoding=UTF-8', '-jar', $jar, '--spring.profiles.active=demo', '--agv.control-mode=mock', '--agv.mock-mode=true', '--server.address=127.0.0.1', '--server.port=8088')
    $service = Start-Process -FilePath java.exe -ArgumentList $options -WorkingDirectory $backend -WindowStyle Hidden -PassThru -RedirectStandardOutput "$run\backend.log" -RedirectStandardError "$run\backend-error.log"
    $until = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Milliseconds 500
        if ($service.HasExited -or (Get-Date) -gt $until) { throw "Startup failed. Check logs in $run" }
        $ports = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners().Port
    } until ($ports -contains 8088)
    Write-Output "Access codes in $run (admin.key or viewer.key)"
    Write-Output 'Press Ctrl+C to stop both services.'
    & node.exe node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5173 --strictPort
} finally {
    if ($service -and !$service.HasExited) { Stop-Process -InputObject $service }
    Pop-Location
}
