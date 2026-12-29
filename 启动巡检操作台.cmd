@echo off
setlocal
set "PROJECT=%~dp0"
if "%PROJECT:~-1%"=="\" set "PROJECT=%PROJECT:~0,-1%"
set "YUETU_PYTHON=%PROJECT%\..\..\.venv\Scripts\python.exe"
if not exist "%YUETU_PYTHON%" set "YUETU_PYTHON=%PROJECT%\..\.venv\Scripts\python.exe"
set "EDITOR=E:\unity\Editors\6000.7.1f1\Editor\Unity.exe"
if not exist "%EDITOR%" goto missing
if not exist "%PROJECT%\Assets\Scenes\ThreeDayReplay.unity" goto missing
if not exist "%YUETU_PYTHON%" goto missing
if exist "%PROJECT%\Temp\UnityLockfile" (
 echo 工程已在 Unity 中打开，请在 Unity 菜单点击 Demo -^> Play Unified Patrol。
 pause
 exit /b 1
)
start "" "%EDITOR%" -projectPath "%PROJECT%" -executeMethod ReplaySetup.Launch -jointV2
exit /b
:missing
echo 请检查 Unity 6000.7.1f1、工程目录或 .venv Python 环境路径。
pause
exit /b 1
