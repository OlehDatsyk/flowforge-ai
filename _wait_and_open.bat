@echo off
setlocal EnableDelayedExpansion
rem Helper for "Start App.bat": polls the health endpoint, then opens the
rem browser once the server responds. Not meant to be run directly.

set URL=http://localhost:8000
set HEALTH_URL=http://localhost:8000/api/health

echo [8/8] Waiting for the server to become healthy...

for /l %%i in (1,1,40) do (
    curl -s -o nul -w "%%{http_code}" %HEALTH_URL% > "%TEMP%\ff_health_check.txt" 2>nul
    set /p STATUS=<"%TEMP%\ff_health_check.txt"
    if "!STATUS!"=="200" goto :open
    timeout /t 1 /nobreak >nul
)

:open
echo     Opening %URL% in your browser...
where chrome >nul 2>nul
if not errorlevel 1 (
    start "" chrome "%URL%"
    goto :eof
)
if exist "C:\Program Files\Google\Chrome\Application\chrome.exe" (
    start "" "C:\Program Files\Google\Chrome\Application\chrome.exe" "%URL%"
    goto :eof
)
if exist "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" (
    start "" "C:\Program Files (x86)\Google\Chrome\Application\chrome.exe" "%URL%"
    goto :eof
)
start "" "%URL%"
