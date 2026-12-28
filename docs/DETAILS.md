# DepositIQ

DepositIQ suggests deposit options that fit what a customer tells it, and shows
the rate, the bank's stability and how much of the money is insured. It
suggests; the customer decides.

This is the first working build: the calculation engine, the database, the web
service and the website. It runs on one computer with one command.

## Run it on your computer

You need **Python 3.10 or newer**. Nothing else.

1. Install Python from https://www.python.org/downloads/ if you do not have it.
   On Windows, tick **"Add python.exe to PATH"** on the first installer screen.
2. Unzip `DepositIQ.zip`. You get a folder named `depositiq`.
3. Start it:
   - **Windows:** double-click `run.bat`.
   - **Mac or Linux:** open Terminal in the folder and type `sh run.sh`.
4. The first start takes a minute while it downloads its libraries. Wait for
   the line `Uvicorn running on http://127.0.0.1:8000`.
5. Open **http://localhost:8000** in your browser.
6. To stop it, click the black window and press **Ctrl + C**.

The first start creates `depositiq.db` and loads the bank data from
`backend/data/seed/`. To reload the data after you edit a CSV file, stop the app,
delete `depositiq.db`, and start it again.

### If you prefer to type the commands yourself

```
python -m venv .venv
.venv\Scripts\activate          (Windows)      source .venv/bin/activate   (Mac, Linux)
pip install -r backend/requirements.txt
python -m uvicorn app.main:app --app-dir backend --port 8000
```

### Run the tests

```
python -m pytest          (in the top folder)
```

188 tests should pass. They cover every formula, the golden cases, full
customer journeys against the real seed data, hostile or broken input, and rules
that must hold for every search. GitHub runs them on every push (`.github/workflows/tests.yml`).

## What is in the folder

| Folder or file | What it is |
| --- | --- |
| `backend/engine/` | All formulas: yield, maturity value, rate slab match, stability score, insurance sizing, suitability score, ranking. No web or database code. |
| `backend/app/` | The web service. `main.py` puts the parts together. `routes/` has the API addresses (public, chat, admin). `services.py` runs a search; `catalog.py` reads bank data for the engine; `schemas.py` checks every request; `security.py` has the request limit, headers and admin check; `config.py` has fixed settings; `agent.py` and `agent_tools.py` are the assistant; `models.py` has the 24 database tables; `seed.py` loads the data. |
| `frontend/public/` | The website: `index.html`, `app.js`, `styles.css`, in the Alder design with light and dark mode. |
| `backend/data/seed/` | The bank data as CSV files. This is the only source of bank figures. |
| `backend/tests/` | Engine tests, end-to-end tests, hostile-input tests and rule checks. `backend/tests/e2e/` is a browser check run by hand; its file explains how. |
| `frontend/styles/`, `frontend/tailwind.config.js`, `frontend/package.json` | Only needed to rebuild `frontend/public/styles.css` after a design change (`cd frontend`, `npm install`, then `npm run build:css`). |
| `Dockerfile`, `docker-compose.yml`, `render.yaml`, `.env.example` | For hosting, with PostgreSQL. `render.yaml` is for Render. |

## Viewing it on a phone or tablet

Start with `run-phone.bat` (Windows) or `run-phone.sh` instead of the usual script. It prints an address such as
`http://192.168.1.5:8000`. Open that address on a phone connected to the same Wi-Fi. Use a Wi-Fi you trust only:
while it runs, anyone on that Wi-Fi can open the site.

## The AI assistant (this is what makes DepositIQ an agent)

The "Ask DepositIQ" button opens a chat. The AI reads the question, chooses a DepositIQ tool, runs it, and explains
the answer in plain words. It also fills in the form and shows the options on the page.

- The AI never supplies a rate, score or rupee figure. Every figure comes from the same engine the form uses.
- It has three tools: find deposit options, read one bank's health figures, and say what data is loaded.
- Long numbers (account, card, Aadhaar, phone) are removed before a message leaves the server. Chats are not saved.
- **To switch it on:** copy `.env.example` to `.env`, paste a free Groq key (console.groq.com) after `GROQ_API_KEY=`,
  restart. An Anthropic key, OpenRouter or Ollama also work; see `.env.example`. Free tiers have daily limits.
  Without a key the assistant says it is switched off and the form still works.
- Questions are limited to 12 a minute per visitor, to stay inside the AI service's limits.

## Automatic rate updates

- `backend/data/sources.csv` lists the bank pages to read. The collector reads them every `COLLECT_EVERY_HOURS` (24 by default).
- It obeys each site's robots.txt, and reads only ordinary HTML rate tables. Pages that show rates in a PDF or
  draw them with JavaScript cannot be read; the run is logged as "no rate table could be read".
- **Nothing goes live by itself.** Each difference waits at `/admin.html`. Set `ADMIN_TOKEN` in `.env` to open that
  page, check the rate on the source page, then approve or reject. Approved rates keep the old row as history.
- Run it once by hand: `cd backend`, then `python -m collector.run`.
- Check each bank's website terms before adding its page.

## What data is loaded

- 37 institutions and 401 rate slabs, all for tenures of one year and longer.
- **Senior citizens:** fixed deposit rates for 27 institutions. **General public:** 14. **NRIs (NRE):** 6.
- **Latur, Maharashtra:** 12 institutions have a branch confirmed in Latur district: SBI, HDFC Bank, Axis Bank, IDBI Bank,
  Bank of Maharashtra, Bank of India, Union Bank of India, Maharashtra Gramin Bank, Latur District Central Co-operative
  Bank, Latur Urban Co-operative Bank, Siddheshwar Sahakari Bank and Yeshwant Nagari Sahakari Bank. Choose
  "Banks in Latur" under question 9 to see only these. This is not a complete list of banks in Latur: no official
  full list was found, and other banks are simply not confirmed yet.
- Rates are not loaded for Bank of India (sources disagreed), Union Bank of India and Latur Urban Co-operative Bank
  (its rate page could not be opened). They are listed as left out, never guessed.
- The local cooperative banks and the Gramin bank publish no health ratios on their pages, so they get a basic check
  only and appear from "medium" risk comfort upwards. Two of them show no date on their rate table, and the district
  bank's table is dated 1 February 2023. All are marked "Confirm with bank".
- **Ratios:** the figures dialog now lists 15 ratios. Six feed the health score, as before. The other nine are shown
  for information with DepositIQ's starting reference points and never change a score. Twelve banks have 10 or more loaded: SBI, HDFC Bank, IDBI Bank,
  Bank of Maharashtra, Bank of India, Union Bank of India, Bank of Baroda, Federal Bank, DCB Bank, RBL Bank, Equitas and
  Ujjivan. The rest show what their source page gave, with the others marked "Not loaded".
- **PIN code:** nine Latur district PIN codes (for example 413512, 413531, 413517) switch on the Latur filter by
  themselves. The match is by district, not by distance to a branch. Other PIN codes are checked only.
- Every rate row carries its own date and source link. The app marks every rate older than 7 days "Confirm with bank".
- Ratios are for September 2026 and come mostly from news reports of the banks' results, not the filings themselves.

To add data, add rows to the CSV files. Leave a cell empty when a figure is not published. Never type an estimate.

## What the screens show

- **Input, then output:** the page shows only the questions. Results, charts and comparisons appear after
  "Show my options" is pressed. A changed answer needs the button again.
- **Closest match:** the first option, in plain words, with three reasons, what it gives up, and the second option.
- **Health colours:** green for Strong and Sound, orange for Watch, red for Weak, grey for not scored. A word always
  goes with the colour.
- **Compare the top 5:** bars for fit, yield, money at maturity, bank health, insured share and each of six ratios,
  plus a return-against-safety chart.
- **See the figures:** a health gauge, each ratio against its ideal value, the fit breakdown, the rate list and sources.
- **PIN code:** asked when "Visit a branch" is chosen. It is checked and not saved. Branch search itself needs branch
  data, which is not loaded.

## Rules built into the code

- The engine decides and ranks. The website only displays what the API returns.
- At least the rate, source and date are shown for every option.
- A missing figure is shown as "Not published" and is left out of scores.
- A guest search saves nothing. No identity, card or account number is asked for.
- Feedback text has long numbers removed before it is saved.
- No bank can be given a higher position; ranking uses only the stored formulas.

## Starting values you should review

These are first settings, not tested rules. They live in
`backend/engine/match.py` (`DEFAULT_CONFIG`) and `backend/data/seed/`.

| Setting | Value now |
| --- | --- |
| Low risk comfort | Insured banks with a stability score of 60 or more |
| Medium risk comfort | Insured banks with a score of 50 or more, or not yet scored |
| High risk comfort | Every institution, including uninsured company deposits |
| Safety part of the fit score | Half stability score, half insured share |
| Stability when no score exists | Counted as 50 (neutral) |
| Credit rating to score | AAA 75, AA+ 65, AA 55, AA- 50, A+ 40 |
| Compounding | Quarterly for every bank, because each bank's method is not loaded |
| Suitability weights | Safety/Return/Liquidity/Access/Extras: 45/25/15/10/5 low, 35/35/15/10/5 medium, 20/50/15/10/5 high |

## Not built yet

Login and saved searches, branch search by PIN code (no branch data is loaded), early-withdrawal penalties, and
rate pages for most banks in `backend/data/sources.csv` (two are listed). The Docker files now pass the AI key and
admin token through from `.env`.

## Hosting later

`docker compose up --build` starts the app with PostgreSQL. Copy `.env.example`
to `.env` and set a real password first. These Docker files were built and run
with PostgreSQL on 28 Dec 2026 and gave the same answers as the SQLite copy. They have
not been run on a public server yet. Before any public release: put the app behind HTTPS
(the app port is open to its own computer only, so a web server such as Caddy must sit in
front), run one copy of the app only (the request limit is kept in that copy's memory),
and complete the legal review listed in the build plan.

## 28 Dec 2026: figures filled from unverified sources

Six banks now show all 15 figures: SBI, HDFC Bank, Bank of Maharashtra, Union Bank of India, Bank of Baroda and Federal Bank.
Some of these figures come from news summaries, rating notes or an older quarter, and a few are worked out by DepositIQ from
published amounts. Each bank's note in "See the figures" says which. Nothing is invented: a figure that was not found anywhere
still shows "Not loaded". Because LCR and bad-loan cover are part of the health score, loading them moved some scores:
SBI 68 to 76, HDFC Bank 79 to 77, IDBI Bank 93 to 87.

## 28 Dec 2026, later: more Latur banks

Latur branches confirmed for Bank of Baroda, ICICI Bank and Punjab National Bank (15 institutions in Latur now).
Union Bank of India rates loaded from a comparison website dated 5 Aug 2026 (unverified; other websites differ).
Five Latur banks show all 15 figures: SBI, HDFC Bank, Bank of Maharashtra, Bank of Baroda, Union Bank of India.

## 28 Dec 2026, afternoon: more deposit types

Tax-saving deposits (each bank's own 5-year fixed deposit rate, shown for 5 years), savings accounts (7 banks) and
company deposits (7 finance companies, 1, 3 and 5 years, uninsured, high risk comfort only) now give suggestions.
All are unverified and marked so. Recurring, flexi and NRO deposits show each bank's fixed deposit rate as a guide, with a note. Current accounts are compared on safety only. FCNR, bulk and company deposits were removed from the list on 28 Dec 2026 because they gave no suggestions on the default answers. The company deposit rates stay in the data files, so the type can be switched back on.
37 institutions and 401 rate slabs in total.
