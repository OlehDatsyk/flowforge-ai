@echo off
setlocal EnableDelayedExpansion
cd /d "%~dp0"

rem Copy these into plain variable names up front -- "ProgramFiles(x86)"
rem contains literal parentheses, which confuses cmd.exe's block parser if
rem referenced directly inside an if (...) ( ... ) block further down.
set "PF64=%ProgramFiles%"
set "PF86=%ProgramFiles(x86)%"

echo ===============================================================
echo  FlowForge AI - Starting Up
echo  Visual AI Workflow Automation ^& Orchestration Platform
echo  Was made by Oleh Datsyk
echo ===============================================================
echo.

rem ---------------------------------------------------------------
rem  Step 1: sanity-check we're in the right folder
rem ---------------------------------------------------------------
if not exist "%~dp0app.py" (
    echo [ERROR] app.py was not found in this folder:
    echo     %~dp0
    echo Make sure "Start App.bat" is inside the flowforge-ai project folder
    echo ^(the download may be incomplete, or this file was moved^).
    echo.
    pause
    exit /b 1
)
if not exist "%~dp0requirements.txt" (
    echo [ERROR] requirements.txt was not found. Your download may be incomplete.
    echo.
    pause
    exit /b 1
)
echo [1/8] Project folder looks OK.

rem ---------------------------------------------------------------
rem  Step 2: find a working Python 3.11+ interpreter
rem ---------------------------------------------------------------
echo [2/8] Looking for Python 3.11 or later...
set "PYTHON_CMD="
set "PYTHON_ARG="

where py >nul 2>nul
if not errorlevel 1 (
    py -3.12 -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_CMD=py"
        set "PYTHON_ARG=-3.12"
        goto :check_version
    )
    py -3.11 -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_CMD=py"
        set "PYTHON_ARG=-3.11"
        goto :check_version
    )
    py -3 -c "import sys" >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON_CMD=py"
        set "PYTHON_ARG=-3"
        goto :check_version
    )
)

for %%C in (python python3) do (
    if not defined PYTHON_CMD (
        %%C -c "import sys" >nul 2>nul
        if not errorlevel 1 (
            set "PYTHON_CMD=%%C"
            set "PYTHON_ARG="
        )
    )
)

:check_version
if not defined PYTHON_CMD (
    echo.
    echo [ERROR] Python was not found on this system.
    echo Install Python 3.11 or later from https://www.python.org/downloads/
    echo IMPORTANT: during installation, check "Add python.exe to PATH".
    echo.
    pause
    exit /b 1
)

"%PYTHON_CMD%" %PYTHON_ARG% -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 11) else 1)" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [ERROR] Found a Python installation, but it is older than 3.11.
    echo Install Python 3.11 or later from https://www.python.org/downloads/
    echo ^(you can have multiple versions installed side by side^).
    echo.
    pause
    exit /b 1
)

for /f "delims=" %%V in ('"%PYTHON_CMD%" %PYTHON_ARG% --version 2^>^&1') do set "PY_VERSION_STRING=%%V"
echo     Using %PY_VERSION_STRING% ^(%PYTHON_CMD% %PYTHON_ARG%^)

rem ---------------------------------------------------------------
rem  Step 3: create or repair the virtual environment
rem ---------------------------------------------------------------
echo [3/8] Checking the virtual environment...
if not exist "%~dp0venv\Scripts\python.exe" (
    if exist "%~dp0venv" (
        echo     Existing venv looks broken - rebuilding it.
        rmdir /s /q "%~dp0venv"
    ) else (
        echo     No virtual environment yet - creating one.
    )
    "%PYTHON_CMD%" %PYTHON_ARG% -m venv "%~dp0venv"
    if errorlevel 1 (
        echo.
        echo [ERROR] Failed to create the virtual environment.
        echo.
        pause
        exit /b 1
    )
) else (
    echo     Existing virtual environment found.
)

rem ---------------------------------------------------------------
rem  Step 4: activate it
rem ---------------------------------------------------------------
echo [4/8] Activating virtual environment...
call "%~dp0venv\Scripts\activate.bat"
if errorlevel 1 (
    echo.
    echo [ERROR] Could not activate the virtual environment.
    echo Try deleting the "venv" folder and running this script again.
    echo.
    pause
    exit /b 1
)

rem ---------------------------------------------------------------
rem  Step 5: install dependencies
rem ---------------------------------------------------------------
echo [5/8] Upgrading pip and installing dependencies ^(this can take a minute the first time^)...
python -m pip install --upgrade pip >nul 2>nul
python -m pip install -r "%~dp0requirements.txt"
if errorlevel 1 (
    echo.
    echo [ERROR] Dependency installation failed. See the output above for details.
    echo Check your internet connection and try again.
    echo.
    pause
    exit /b 1
)

rem ---------------------------------------------------------------
rem  Step 6: environment file
rem ---------------------------------------------------------------
echo [6/8] Checking environment configuration...
if not exist "%~dp0.env" (
    echo     No .env file found - creating one from .env.example.
    copy /y "%~dp0.env.example" "%~dp0.env" >nul
    echo.
    echo     -----------------------------------------------------------
    echo     FlowForge AI works without any AI keys, but AI nodes will
    echo     report "No AI provider configured." until you add at least
    echo     one of the following to your new .env file:
    echo         OPENAI_API_KEY=...
    echo         ANTHROPIC_API_KEY=...
    echo         GEMINI_API_KEY=...
    echo     -----------------------------------------------------------
    echo.
) else (
    echo     .env already exists - leaving it as-is.
)

rem ---------------------------------------------------------------
rem  Step 7: start the server in its own window
rem ---------------------------------------------------------------
echo [7/8] Starting the FlowForge AI server in a new window...
echo     Server logs will appear in that window. Close it ^(or press CTRL+C
echo     inside it^) to stop the server.
start "FlowForge AI Server" cmd /k "cd /d "%~dp0" && call venv\Scripts\activate.bat && uvicorn app:app --host 127.0.0.1 --port 8000 --reload"

rem ---------------------------------------------------------------
rem  Step 8: wait for it to become healthy, then open the browser
rem ---------------------------------------------------------------
echo [8/8] Waiting for the server to become healthy...
set "HEALTHY=0"
for /l %%i in (1,1,40) do (
    if "!HEALTHY!"=="0" (
        powershell -NoProfile -Command "try { $r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/health' -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { exit 0 } else { exit 1 } } catch { exit 1 }" >nul 2>nul
        if not errorlevel 1 (
            set "HEALTHY=1"
        ) else (
            timeout /t 1 /nobreak >nul
        )
    )
)

if "%HEALTHY%"=="1" (
    echo     Server is healthy. Opening http://localhost:8000 ...
) else (
    echo     The server did not respond within 40 seconds. Opening the
    echo     browser anyway - check the server window for error details.
)

where chrome >nul 2>nul
if not errorlevel 1 (
    start "" chrome "http://localhost:8000"
    goto :done
)
if exist "%PF64%\Google\Chrome\Application\chrome.exe" (
    start "" "%PF64%\Google\Chrome\Application\chrome.exe" "http://localhost:8000"
    goto :done
)
if exist "%PF86%\Google\Chrome\Application\chrome.exe" (
    start "" "%PF86%\Google\Chrome\Application\chrome.exe" "http://localhost:8000"
    goto :done
)
start "" "http://localhost:8000"

:done
echo.
echo ===============================================================
echo  FlowForge AI is running in the "FlowForge AI Server" window.
echo  This launcher window can be closed safely - it is not the server.
echo  Local URL:  http://localhost:8000
echo  Health:     http://localhost:8000/api/health
echo ===============================================================
echo.
pause
