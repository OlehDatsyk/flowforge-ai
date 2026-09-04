#!/bin/bash
# =============================================================================
# FlowForge AI - Starting Up
# Visual AI Workflow Automation & Orchestration Platform
# Was made by Oleh Datsyk
#
# NOTE: macOS Gatekeeper may show "cannot be opened because it is from an
# unidentified developer" the FIRST time you double-click this file (this is
# normal for any script downloaded from the internet, not a bug in the app).
# If that happens: right-click (or Control-click) this file in Finder and
# choose "Open", then confirm "Open" in the dialog that appears. You only
# need to do this once. See INSTRUCTION.md for details with screenshots.
# =============================================================================
cd "$(dirname "$0")" || {
    echo "[ERROR] Could not change into the folder containing this script."
    read -n 1 -s -r -p "Press any key to close this window..."
    exit 1
}

echo "==============================================================="
echo " FlowForge AI - Starting Up"
echo " Visual AI Workflow Automation & Orchestration Platform"
echo " Was made by Oleh Datsyk"
echo "==============================================================="
echo

# -----------------------------------------------------------------------
# Step 1: sanity-check we're in the right folder
# -----------------------------------------------------------------------
if [ ! -f "app.py" ]; then
    echo "[ERROR] app.py was not found in this folder:"
    echo "    $(pwd)"
    echo "Make sure \"Start App (Mac).command\" is inside the flowforge-ai"
    echo "project folder (the download may be incomplete, or this file was"
    echo "moved out on its own)."
    echo
    read -n 1 -s -r -p "Press any key to close this window..."
    exit 1
fi
if [ ! -f "requirements.txt" ]; then
    echo "[ERROR] requirements.txt was not found. Your download may be incomplete."
    echo
    read -n 1 -s -r -p "Press any key to close this window..."
    exit 1
fi
echo "[1/8] Project folder looks OK."

# -----------------------------------------------------------------------
# Step 2: find a working Python 3.11+ interpreter
# -----------------------------------------------------------------------
echo "[2/8] Looking for Python 3.11 or later..."
PYTHON_BIN=""
for candidate in python3.13 python3.12 python3.11 python3 python; do
    if command -v "$candidate" >/dev/null 2>&1; then
        if "$candidate" -c "import sys; sys.exit(0 if sys.version_info[:2] >= (3, 11) else 1)" >/dev/null 2>&1; then
            PYTHON_BIN="$candidate"
            break
        fi
    fi
done

if [ -z "$PYTHON_BIN" ]; then
    echo
    echo "[ERROR] Python 3.11 or later was not found on this system."
    echo "Install it from https://www.python.org/downloads/"
    echo "(or, if you use Homebrew: brew install python@3.12)"
    echo
    read -n 1 -s -r -p "Press any key to close this window..."
    exit 1
fi
PY_VERSION_STRING=$("$PYTHON_BIN" --version 2>&1)
echo "    Using $PY_VERSION_STRING ($(command -v "$PYTHON_BIN"))"

# -----------------------------------------------------------------------
# Step 3: create or repair the virtual environment
# -----------------------------------------------------------------------
echo "[3/8] Checking the virtual environment..."
if [ ! -x "venv/bin/python" ]; then
    if [ -d "venv" ]; then
        echo "    Existing venv looks broken - rebuilding it."
        rm -rf venv
    else
        echo "    No virtual environment yet - creating one."
    fi
    if ! "$PYTHON_BIN" -m venv venv; then
        echo
        echo "[ERROR] Failed to create the virtual environment."
        echo
        read -n 1 -s -r -p "Press any key to close this window..."
        exit 1
    fi
else
    echo "    Existing virtual environment found."
fi

# -----------------------------------------------------------------------
# Step 4: activate it
# -----------------------------------------------------------------------
echo "[4/8] Activating virtual environment..."
# shellcheck disable=SC1091
if ! source venv/bin/activate; then
    echo
    echo "[ERROR] Could not activate the virtual environment."
    echo "Try deleting the \"venv\" folder and running this script again."
    echo
    read -n 1 -s -r -p "Press any key to close this window..."
    exit 1
fi

# -----------------------------------------------------------------------
# Step 5: install dependencies
# -----------------------------------------------------------------------
echo "[5/8] Upgrading pip and installing dependencies (this can take a minute the first time)..."
python -m pip install --upgrade pip >/dev/null 2>&1
if ! python -m pip install -r requirements.txt; then
    echo
    echo "[ERROR] Dependency installation failed. See the output above for details."
    echo "Check your internet connection and try again."
    echo
    read -n 1 -s -r -p "Press any key to close this window..."
    exit 1
fi

# -----------------------------------------------------------------------
# Step 6: environment file
# -----------------------------------------------------------------------
echo "[6/8] Checking environment configuration..."
if [ ! -f ".env" ]; then
    echo "    No .env file found - creating one from .env.example."
    cp .env.example .env
    echo
    echo "    -----------------------------------------------------------"
    echo "    FlowForge AI works without any AI keys, but AI nodes will"
    echo "    report \"No AI provider configured.\" until you add at least"
    echo "    one of the following to your new .env file:"
    echo "        OPENAI_API_KEY=..."
    echo "        ANTHROPIC_API_KEY=..."
    echo "        GEMINI_API_KEY=..."
    echo "    -----------------------------------------------------------"
    echo
else
    echo "    .env already exists - leaving it as-is."
fi

# -----------------------------------------------------------------------
# Step 7: quick heads-up if port 8000 already looks busy
# -----------------------------------------------------------------------
if command -v curl >/dev/null 2>&1; then
    if curl -s -o /dev/null --max-time 1 "http://127.0.0.1:8000/api/health" 2>/dev/null; then
        echo
        echo "    [NOTICE] Something is already answering on http://localhost:8000"
        echo "    -- FlowForge AI may already be running in another window."
        echo "    Opening your browser to it now; if you wanted a second copy,"
        echo "    stop the other one first and re-run this script."
        open "http://localhost:8000" 2>/dev/null
        echo
        read -n 1 -s -r -p "Press any key to close this window..."
        exit 0
    fi
fi

# -----------------------------------------------------------------------
# Step 8: start the server (foreground) and open the browser once healthy
# -----------------------------------------------------------------------
echo "[7/8] Starting the FlowForge AI server..."
echo "    Server logs will appear below. Press CTRL+C to stop the server."
echo

(
    HEALTH_URL="http://127.0.0.1:8000/api/health"
    URL="http://localhost:8000"
    echo "[8/8] Waiting for the server to become healthy..."
    HEALTHY=0
    for _ in $(seq 1 40); do
        CODE=$(curl -s -o /dev/null -w "%{http_code}" --max-time 2 "$HEALTH_URL" 2>/dev/null)
        if [ "$CODE" = "200" ]; then
            HEALTHY=1
            break
        fi
        sleep 1
    done
    if [ "$HEALTHY" = "1" ]; then
        echo "    Server is healthy. Opening $URL ..."
    else
        echo "    The server did not respond within 40 seconds. Opening the"
        echo "    browser anyway - check the log above for error details."
    fi
    open "$URL" 2>/dev/null
) &

uvicorn app:app --host 127.0.0.1 --port 8000 --reload
UVICORN_EXIT=$?

echo
if [ "$UVICORN_EXIT" != "0" ]; then
    echo "[ERROR] The server exited with an error (see the log above)."
    echo "A common cause is that port 8000 is already in use by something else."
else
    echo "Server stopped."
fi
read -n 1 -s -r -p "Press any key to close this window..."
