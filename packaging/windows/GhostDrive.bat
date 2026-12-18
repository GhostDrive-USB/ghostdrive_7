@echo off
rem Launches GhostDrive from this folder. GhostDrive.exe needs the _internal
rem folder next to it, which holds python312.dll and every other library.
setlocal
set "HERE=%~dp0"

if not exist "%HERE%app\GhostDrive.exe" goto :not_extracted
if not exist "%HERE%app\_internal" goto :not_extracted

start "" "%HERE%app\GhostDrive.exe" %*
exit /b 0

:not_extracted
echo.
echo  GhostDrive can't find its files next to this launcher.
echo.
echo  This usually means it was opened from inside the .zip file.
echo  Right-click the downloaded zip, choose "Extract All...", then open
echo  GhostDrive.bat from the extracted folder.
echo.
pause
exit /b 1
