# Airport Investment Intelligence Agent

A take-home implementation for screening US airports for possible expansion or
modernization opportunities. It combines deterministic aviation analytics and scoring
with an LLM conversational layer that explains results and handles follow-up questions.

The product is an investment-screening aid, not a capital-planning, financial feasibility,
or expected-ROI model.

## Key capabilities

- Rolling airport demand, capacity, growth, load-factor, congestion, and long-haul metrics
- Deterministic Expansion Opportunity Score with percentile and component breakdowns
- Nationally normalized regional rankings, including New England (`US-NE`)
- Deterministic airport comparisons, particularly congestion-pressure proxies
- Conversational questions and client-managed follow-up history
- Explicit analysis periods, sources, assumptions, missing values, and limitations

## Architecture

The React/Vite frontend sends chat messages and prior conversation history to FastAPI.
The OpenAI Responses API selects from four validated, read-only tools backed by local
Python services. Those services read precomputed BTS artifacts and remain solely
responsible for metrics, scores, comparisons, and rankings. The LLM orchestrates and
explains; it does not calculate or alter analytical results.

Large BTS files are downloaded and aggregated in reproducible preparation steps rather
than queried during API requests. See [DESIGN.md](DESIGN.md) for the architecture diagram,
data pipeline, agent design, assumptions, and tradeoffs.

## Data sources

- **US Bureau of Transportation Statistics — T-100 Segment (All Carriers):** official
  source for departing passengers, seats, performed departures, distance, load factor,
  and growth metrics.
- **US Bureau of Transportation Statistics — Reporting Carrier On-Time Performance:**
  official source for departure-delay, taxi-out, and cancellation observations.
- **OurAirports:** community-maintained airport identity and location metadata. It is not
  an official BTS or FAA operational source and is not used to calculate scores.

Data is gathered programmatically from publicly accessible data endpoints. The authoritative
BTS aviation metrics come from TranStats T-100 and On-Time Performance ZIP/CSV exports over
HTTP; OurAirports metadata comes from its public CSV endpoint over HTTP. These are downloadable
public datasets, not formal JSON/REST APIs.

The API never downloads BTS data during a request. Preparation caches raw archives under
`data/raw/` and writes small API-ready artifacts under `data/derived/`.

## Scoring model

All inputs below are empirical midrank percentiles from one fixed eligible national airport
universe:

```text
Demand Strength =
    40% passenger-volume percentile
  + 60% passenger-growth percentile

Congestion Pressure =
    50% departure-delay percentile
  + 50% mean-taxi-out percentile

Infrastructure Pressure =
    40% load-factor percentile
  + 60% congestion-pressure percentile

Expansion Opportunity Score =
    100 * sqrt(Demand Strength * Infrastructure Pressure)
```

The final score is rounded to a whole number. Missing required inputs produce
`score_status: "insufficient_data"` and a null score; weights are not redistributed.

## Setup and local run

Requirements:

- Python 3.12
- Node.js and npm
- An OpenAI API key for `/chat` only

Deterministic metrics, analysis, and ranking endpoints work without an OpenAI key.

### 1. Backend environment

From the repository root in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit the new `.env` file and set `OPENAI_API_KEY`. `OPENAI_MODEL` is optional and already
has a default in `.env.example`. Do not commit `.env`.

### 2. Prepare aviation data

```powershell
python -m scripts.prepare_t100_data
python -m scripts.prepare_ontime_data
```

The first run downloads bounded official BTS exports and may take several minutes. Cached
raw files are reused on later runs. Add `--refresh` to either command to redownload its
source files.

### 3. Run the backend

```powershell
python -m uvicorn app.main:app --reload
```

- API: `http://127.0.0.1:8000`
- Interactive API documentation: `http://127.0.0.1:8000/docs`

### 4. Run the frontend

In a second terminal:

```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173`. The Vite development server proxies `/chat` to FastAPI at
`http://127.0.0.1:8000`, so local CORS configuration is unnecessary.

## Example questions

- Which airports in New England are strong candidates for terminal expansion?
- Compare LAX and Santa Ana airport congestion levels.
- What percentage of long-haul flights are out of Anchorage airport?
- What is the unmet flight demand in SFO airport and why?

The SFO question intentionally tests whether the agent distinguishes observed demand and
pressure proxies from true unmet demand, which these datasets cannot directly measure.

## Testing

Run the 16 deterministic unit, API, and mocked-agent tests:

```powershell
python -m pytest
```

Run the frontend production build:

```powershell
cd frontend
npm run build
```

The current suite has 16 passing tests, and the frontend production build passes. OpenAI
calls are mocked in pytest so automated tests require no API key. Live OpenAI behavior is
smoke-tested separately with a configured key against the four example questions and a
follow-up conversation.

## Important limitations

- The Expansion Opportunity Score is a screening score, not expected ROI or proof that
  construction is required.
- Departure delay and taxi-out are operational-pressure proxies, not direct terminal or
  runway capacity measurements.
- Long-haul means at least 1,500 statute miles by product assumption, not by BTS definition.
- On-Time data does not cover every airport operation; scoring requires at least 1,000
  covered flights for each congestion proxy.
- Small-base growth can cause smaller airports to receive high growth percentiles.
- These datasets cannot directly measure true unmet demand or establish delay causality.

See [DESIGN.md](DESIGN.md) for full assumptions, limitations, and design rationale.

## Repository structure

```text
.
|-- app/
|   |-- agent/              # OpenAI prompt, tool schemas, and bounded tool loop
|   |-- analytics/          # Deterministic KPI and scoring functions
|   |-- services/           # Data access, artifact loading, and rankings
|   |-- main.py             # FastAPI routes and dependencies
|   `-- models.py           # Pydantic API and artifact models
|-- data/
|   |-- raw/                # Cached BTS downloads; generated and ignored
|   `-- derived/            # Prepared API artifacts; generated and ignored
|-- frontend/               # React/Vite chat interface
|-- scripts/                # Reproducible BTS preparation commands
|-- tests/                  # Unit, API, scoring, and mocked-agent tests
|-- .env.example            # Local configuration template
|-- DESIGN.md               # Detailed architecture and design rationale
`-- requirements.txt        # Python dependencies
```
