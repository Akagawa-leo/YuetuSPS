@echo off
setlocal
cd /d "%~dp0"
echo 1. Built-in simulation (offline)
echo 2. Wheel stand - real vehicle (no legacy sensor interlock)
echo 3. Run offline checks
echo 4. Set up Python environment and open simulation
echo 5. Talking assessment presenter - offline preview
echo 6. Set up natural Mandarin voices and open preview
choice /c 123456 /n /m "Select 1-6: "
if errorlevel 7 exit /b 1
if not errorlevel 1 exit /b 1
set "args=-Mode Sim"
if errorlevel 2 set "args=-Mode Stand"
if errorlevel 3 set "args=-Mode Check"
if errorlevel 4 set "args=-Mode Sim -Setup"
if errorlevel 5 set "args=-Mode VoicePreview"
if errorlevel 6 set "args=-Mode VoicePreview -Setup"
powershell.exe -NoProfile -File "%~dp0Start-Patrol.ps1" %args%
pause
