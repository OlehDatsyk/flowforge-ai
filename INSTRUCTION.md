# FlowForge AI — Beginner's Guide

This guide walks through everything from "what is this" to "it's live on Render", assuming no prior experience with Python or FastAPI.

## 1. What is FlowForge AI?

FlowForge AI is a visual, drag-and-drop automation tool you run on your own computer (or deploy to the cloud). You build a workflow by connecting boxes ("nodes") on a canvas — a trigger, some AI processing, a condition, an HTTP call — and FlowForge actually runs it: calling real AI providers, making real HTTP requests, saving real data, and showing you exactly what happened, live.

## 2. Requirements

- A computer running Windows or macOS
- About 200MB of free disk space
- Internet access (only needed if you want to use AI features or call external HTTP APIs — the app itself runs fully offline)

## 3. Installing Python

FlowForge AI needs **Python 3.11 or newer**.

- **Windows**: Download from [python.org/downloads](https://www.python.org/downloads/). During install, **check the box "Add Python to PATH"** — this matters.
- **macOS**: Download from [python.org/downloads](https://www.python.org/downloads/), or if you use Homebrew: `brew install python@3.12`.

To check it worked, open a terminal (Command Prompt/PowerShell on Windows, Terminal on macOS) and run `python --version` (or `python3 --version` on macOS). You should see `Python 3.11.x` or higher.

## 4. (Optional) Installing VS Code

Not required to run the app, but nice for looking at the code: download [Visual Studio Code](https://code.visualstudio.com/), then open the `flowforge-ai` folder with **File > Open Folder**.

## 5. Getting the Project Set Up

Download or clone the project so you have a folder called `flowforge-ai` on your computer, containing `app.py`, `requirements.txt`, and everything else.

## 6. The `.env` File

FlowForge AI reads its configuration (AI keys, limits) from a file called `.env` in the project folder. You don't need to create this yourself — the startup scripts create it automatically from `.env.example` the first time you run them. You can also copy it manually:

```
cp .env.example .env       (macOS/Linux)
copy .env.example .env     (Windows)
```

Open `.env` in any text editor to add API keys later.

## 7. Getting an OpenAI Key

Go to [platform.openai.com](https://platform.openai.com/), sign in, create an API key under **API Keys**, and paste it into `.env` as `OPENAI_API_KEY=sk-...`. This is entirely optional — skip it if you don't want to use OpenAI.

## 8. Getting a Claude (Anthropic) Key

Go to [console.anthropic.com](https://console.anthropic.com/), sign in, create a key, and paste it into `.env` as `ANTHROPIC_API_KEY=sk-ant-...`.

## 9. Getting a Gemini Key

Go to [aistudio.google.com](https://aistudio.google.com/), sign in, create an API key, and paste it into `.env` as `GEMINI_API_KEY=...`.

You only need **one** of these three keys for AI nodes to work — FlowForge will automatically use whichever provider(s) you've configured. With none configured, everything else in the app still works; AI nodes will just report "No AI provider configured."

## 10. Manual Startup (any OS)

```bash
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8000 --reload
```

Then open your browser to **http://localhost:8000**.

## 11. Windows Startup

Double-click **`Start App.bat`** inside the project folder. It will:

1. Find Python on your system
2. Create (or rebuild, if broken) a virtual environment in `venv\`
3. Install all dependencies
4. Create `.env` if it doesn't exist yet
5. Start the server
6. Wait for it to become healthy, then open it in Chrome (or your default browser)

Keep the black window open — that's the running server. Close it (or press Ctrl+C inside it) to stop the app.

## 12. macOS Startup

First time only, allow the script to run:

```bash
chmod +x "Start App (Mac).command"
```

Then double-click **`Start App (Mac).command`** in Finder. It does the same steps as the Windows script, using `venv/bin/python`, and opens `http://localhost:8000` automatically. Keep the Terminal window open while you use the app; press Ctrl+C there to stop it.

> If macOS warns the file is from an unidentified developer, right-click the file, choose **Open**, and confirm once.

## 13. The Dashboard

Once the app is open, you'll land on the **Dashboard** — real counts of your workflows, executions, and AI calls pulled straight from the database. It starts with two seeded **DEMO** workflows so you have something to click Run on immediately.

## 14. Creating a Workflow

Go to **Workflows > + New Workflow**, give it a name, and you'll land in the visual editor.

## 15. Adding Nodes

Drag a node from the left sidebar onto the canvas, or just click it — it'll drop onto the canvas near a random spot. Every workflow needs exactly one trigger node (Manual Trigger, Webhook Trigger, or Schedule Trigger) to start it.

## 16. Connecting Nodes

Drag from the small circle on the **right edge** of one node (an output port) to the circle on the **left edge** of another (an input port). A curved line appears once connected. Click a connection line to delete it.

## 17. Configuring Nodes

Click any node to open its configuration form in the right-hand panel. Fields are generated automatically based on that node's type — an HTTP node shows Method/URL/Headers, an AI node shows Provider/Prompt, and so on.

## 18. Expressions

Most text fields accept `{{ expressions }}` to pull in data from earlier in the workflow:

- `{{trigger.body.message}}` — data that started the workflow
- `{{nodes.my_node_id.output.some_field}}` — output from a specific earlier node
- `{{variables.my_variable}}` — a value set by a Set Variable node

There is no code execution here — just safe, restricted path lookups. If an expression can't be resolved (e.g. the field doesn't exist), that node will fail with a clear error rather than silently doing the wrong thing.

## 19. Data Mapping

Chain nodes together and reference earlier outputs by their node id — e.g. after an AI Classifier node named `classify`, a Condition node can check `{{nodes.classify.output.category}}`.

## 20. Conditions

Add a **Condition** node, pick a field (often an expression), an operator (equals, contains, greater than, etc.), and a comparison value. It produces two outputs, **TRUE** and **FALSE** — connect only the branch(es) you need.

## 21. Branching

Anything connected only to the inactive branch of a Condition or Switch is automatically marked **Skipped** — it never actually runs, and you'll see that clearly in the execution results.

## 22. AI Nodes

Four AI node types are available: **AI Prompt** (free-form), **AI Structured Extractor** (define expected fields, get back structured JSON), **AI Classifier** (categorize into your chosen categories), and **AI Summarizer** (short/medium/detailed). Each lets you choose a specific provider or "Automatic" (tries your configured providers in order, falling back only on failure).

## 23. The HTTP Node

Add an **HTTP Request** node to call any external API — set the method, URL, headers, query parameters, and body. For safety, requests to localhost, private networks, and cloud metadata endpoints are blocked by default (see SECURITY.md).

## 24. The Data Store

**Save Data** nodes write into named collections; visit **Data Store** in the sidebar to browse, inspect, and delete records created by your workflows.

## 25. Webhooks

Add a **Webhook Trigger** node to a workflow, save it, then go to **Webhooks > + New Webhook**, pick the workflow, choose Test or Production mode, and optionally set a secret. You'll get a unique URL — POST JSON to it to trigger the workflow. Production mode only works while the workflow is **Active**.

## 26. Scheduling

Add a **Schedule Trigger** node, save the workflow, then go to **Schedules > + New Schedule** and pick an interval (minimum 60 seconds). The workflow must be **Active** for scheduled runs to actually fire.

## 27. Validation

Click **Validate** in the editor at any time to check for cycles, missing configuration, bad connections, and broken expressions before you run anything.

## 28. Running a Workflow

Click **Run Workflow**, optionally edit the JSON input, and confirm. You'll immediately be watching it execute live.

## 29. Live Execution

While a workflow runs, node boxes on the canvas change color and label to show Pending/Running/Success/Failed/Skipped, and the bottom panel lists each node's status and duration in real time (over WebSocket, with automatic fallback to polling if the socket can't connect).

## 30. Execution History

Visit **Executions** to see every run ever made, filterable by workflow, status, and trigger type. Click into one for the full timeline, inputs, outputs, and any errors.

## 31. Errors

Every error in FlowForge AI is a structured object with a `code`, a human `message`, the `node_id` it happened on, and whether it's `retryable`. The whole app is built to never crash outright — a node failing shows up in history instead of taking down the server.

## 32. Retries

Set a node's **On Failure** to **Retry** to have it automatically retry (with a delay) up to 3 times if it fails. From an execution's detail page you can also retry the whole workflow with its original input — note this starts a brand-new execution and may repeat side effects like HTTP POSTs.

## 33. Templates

Visit **Templates** for five ready-made, working workflows. Clicking **Use Template** creates your own independent, editable copy — the template itself never changes.

## 34. The AI Workflow Assistant

Go to **AI Assistant**, describe what you want in plain English, and it proposes a full workflow using only real, registered node types (never inventing an integration that doesn't exist). Review the proposal and validation result, then click **Create Workflow** — nothing is saved automatically.

## 35. Security

Read `SECURITY.md` for the full picture: no `eval`/`exec` anywhere, SSRF protection on outbound HTTP, secret redaction everywhere, and prompt-injection mitigation for AI nodes.

## 36. Putting it on GitHub

```bash
cd flowforge-ai
git init
git add .
git commit -m "Initial commit: FlowForge AI"
git branch -M main
git remote add origin https://github.com/<your-username>/flowforge-ai.git
git push -u origin main
```

`.gitignore` already excludes `.env`, your local database, and virtual environment — only source code and `.env.example` are committed.

## 37. Deploying to Render

1. Push the project to GitHub (step 36).
2. On [render.com](https://render.com), click **New > Web Service**, connect your repository.
3. Render should detect `render.yaml` automatically; otherwise set:
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app:app --host 0.0.0.0 --port $PORT`
4. In the Render dashboard, add your real `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` (optional) as environment variables. Never put real keys in `render.yaml` or in git.
5. Deploy. Render gives you a public URL like `https://flowforge-ai.onrender.com`.

## 38. Environment Variables on Render

Same variables as `.env.example`. `render.yaml` pre-fills the safe defaults (limits, `ALLOW_PRIVATE_HTTP_REQUESTS=false`, `WEB_CONCURRENCY=1`); you only need to add your AI keys and, optionally, `DATABASE_URL` if you're using PostgreSQL instead of SQLite.

## 39. Render Limitations

Render's free-tier disk is ephemeral, so a SQLite database will reset on redeploy. For anything you want to persist long-term, connect a managed PostgreSQL database via `DATABASE_URL` — no code changes needed. Also keep `WEB_CONCURRENCY=1`: the built-in scheduler is single-process and will double-fire schedules with more than one worker.

## 40. Troubleshooting

- **"Python was not found"**: reinstall Python and make sure "Add to PATH" was checked (Windows), or use `python3` (macOS).
- **Dependency install fails**: make sure you have internet access and are using Python 3.11+; delete the `venv` folder and re-run the start script to rebuild it from scratch.
- **Port 8000 already in use**: stop whatever else is using it, or run `uvicorn app:app --host 127.0.0.1 --port 8001 --reload` and open `http://localhost:8001`.
- **AI node says "No AI provider configured"**: add at least one API key to `.env` and restart the server.
- **Webhook returns 403 "Production webhook execution requires..."**: activate the workflow first (top bar > Activate).
- **Schedule never fires**: make sure both the schedule is Enabled *and* the workflow is Active.

## 41. Stopping the Application

Close the terminal/command window the server is running in, or click inside it and press **Ctrl+C**. Your data stays in `flowforge.db` in the project folder for next time.

---

Built by **Oleh Datsyk**.
