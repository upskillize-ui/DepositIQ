# DepositIQ

DepositIQ suggests bank deposit options that fit what a customer tells it. For each option it shows the rate, the bank's health and how much of the money is insured. It suggests; the customer decides.

## Run it

You need **Python 3.10 or newer**. On Windows, tick **"Add python.exe to PATH"** when you install Python.

1. Download this repository: **Code → Download ZIP**, then unzip it. Or run `git clone https://github.com/upskillize-ui/DepositIQ.git`.
2. Start it:
   - **Windows:** double-click `run.bat`
   - **Mac or Linux:** run `sh run.sh` in the folder
3. Wait for the line `Uvicorn running on http://127.0.0.1:8000`. The first start takes 1 to 3 minutes.
4. Open **http://localhost:8000** in your browser.
5. To stop it, press **Ctrl + C** in that window.

To open it on a phone on the same Wi-Fi, start with `run-phone.bat` or `run-phone.sh` instead. Use a Wi-Fi you trust.

## Switch on the AI assistant (optional)

The form works without it. To use the "Ask DepositIQ" chat:

1. Copy `.env.example` to a new file named `.env`.
2. Get a free key at https://console.groq.com and paste it after `GROQ_API_KEY=`.
3. Restart the app.

**Never share or upload `.env`.** It is listed in `.gitignore`, so git leaves it out.

## Tech stack

| Layer | What it uses |
| --- | --- |
| Backend | Python, FastAPI, Uvicorn |
| Database | SQLite (`depositiq.db`) through SQLAlchemy 2. PostgreSQL by setting `DATABASE_URL`. |
| Scoring and ranking | Plain Python package (`backend/engine/`), no outside dependencies |
| Frontend | Static HTML and plain JavaScript, served by FastAPI |
| Styling | Tailwind CSS v3, compiled into `frontend/public/styles.css` |
| AI assistant | Groq (free tier). Anthropic, OpenRouter or Ollama also work; see `.env.example`. |
| Rate collector | Python script that reads bank rate pages and queues changes for approval at `/admin.html` |
| Data | CSV files in `backend/data/seed/`, loaded at start-up |
| Tests | pytest, 188 tests |

## Folders

| Folder | What it holds |
| --- | --- |
| `backend/app/` | The web service: `main.py` puts it together, `routes/` holds the API addresses, `services.py` does the work, `security.py` protects it |
| `backend/engine/` | All formulas and the ranking |
| `backend/collector/` | The rate collector |
| `backend/data/seed/` | Bank data as CSV files |
| `backend/tests/` | The tests. `e2e/` inside it is a browser check that is run by hand |
| `frontend/public/` | The website the visitor sees |
| `frontend/styles/` | The design source, only needed to rebuild `styles.css` |
| `docs/` | The full guide |

The start scripts, `Dockerfile`, `docker-compose.yml`, `render.yaml` and `.env` stay in the top folder.

## Common tasks

| Task | How |
| --- | --- |
| Run the tests | `python -m pytest` in the top folder (188 should pass) |
| Reload data after editing a CSV | Stop the app, delete `depositiq.db`, start it again |
| Open the rate approval page | Set `ADMIN_TOKEN` in `.env`, then open `/admin.html` |
| Run the rate collector once | `cd backend`, then `python -m collector.run` |

## Know before you rely on it

- Some bank figures come from news reports or older quarters, not the banks' own filings. The app marks these, and marks every rate older than 7 days "Confirm with bank".
- A figure that is not published shows "Not published". Nothing is estimated.
- The Docker files were built and run with PostgreSQL on 28 Dec 2026. `render.yaml` deploys the same image on Render's free plan, where the site sleeps when idle and the free database is deleted after 30 days.
- Not built yet: login, saved searches, branch search by PIN code, early-withdrawal penalties.

Full details (data loaded, scoring settings, screens, hosting): [docs/DETAILS.md](docs/DETAILS.md)
