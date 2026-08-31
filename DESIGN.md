# Airport Investment Intelligence Agent — Architecture and Design

## 1. Problem framing

The product helps investment analysts screen US airports for potential expansion or
modernization opportunities. It combines demand, utilization, and operational-pressure
signals into comparable airport metrics and a deterministic Expansion Opportunity Score,
then exposes the results through an API and conversational interface.

This is an early-stage screening tool. It is not a capital-planning system, financial
model, forecast of expected ROI, or proof that a terminal or runway project is required.
Its output is intended to prioritize deeper diligence, which would require airport master
plans, terminal design capacity, capital costs, local forecasts, land constraints, and
commercial assumptions not present here.

## 2. Architecture

```text
                         offline preparation
  BTS T-100 ZIPs ───────────────┐
                                ├── deterministic aggregation/scoring
  BTS On-Time monthly ZIPs ─────┘             │
                                              v
                                  data/derived/*.json
                                              │
  OurAirports CSV ──> metadata service ───────┤
                                              v
  React/Vite UI ── POST /chat ──> FastAPI ──> deterministic tool layer
       │                              │                 │
       └── client-managed history ────┘                 v
                                           OpenAI Responses API
                                      (orchestration and explanation)
```

- **Frontend:** a single-page React/Vite chat interface. It renders Markdown/GFM,
  maintains user and assistant messages in component state, and sends the prior messages
  as `history` with each `/chat` request. Vite proxies `/chat` to FastAPI in local
  development.
- **API:** FastAPI provides health, airport metadata, metrics, analysis, rankings, and chat
  endpoints. Pydantic validates request, response, artifact, and tool-argument shapes.
- **Analytics:** pure Python functions calculate ratios, growth, percentiles, component
  scores, the final score, and deterministic ranking order. The LLM does not implement
  this logic.
- **Sources:** BTS T-100 Segment (All Carriers) supplies departing passengers, seats,
  performed departures, distance, and growth inputs. BTS Reporting Carrier On-Time
  Performance supplies delay, taxi-out, and cancellation observations. OurAirports
  supplies airport identity and location metadata and is cached in memory for one hour.
  The authoritative BTS metrics are gathered programmatically from public TranStats
  download endpoints as ZIP/CSV exports over HTTP; OurAirports metadata is retrieved from
  its public CSV endpoint over HTTP. These are downloadable public aviation datasets, not
  formal JSON/REST APIs.
- **Agent:** the OpenAI Responses API selects from a closed set of local read-only tools.
  Tool results are returned to the model as structured function-call outputs for grounded
  explanation.

Conversation state is intentionally client-managed. The backend stores no sessions: the
caller sends `{message, history}` and receives `{answer, tools_used, assumptions}`.

## 3. Data pipeline

Preparation is reproducible and separate from request handling:

1. `python -m scripts.prepare_t100_data` downloads selected columns from bounded annual
   BTS T-100 exports, caches ZIPs under `data/raw/t100`, validates numeric fields, and
   aggregates US-origin service-class-F departures by airport and month.
2. It selects the latest 24 consecutive available months, using the latest 12 as the
   current period and the immediately preceding 12 as the comparison period. It writes
   `data/derived/t100_airport_metrics.json`.
3. `python -m scripts.prepare_ontime_data` downloads only the 12 monthly On-Time files
   matching the T-100 current period, caches them under `data/raw/ontime`, and writes
   `data/derived/ontime_airport_metrics.json` and
   `data/derived/airport_analysis.json`.
4. API services validate and cache the small derived JSON artifacts in process. API
   requests never contact BTS.

Preprocessing avoids repeatedly downloading and scanning large national source files on
interactive requests. It also fixes the comparison period and national universe at
preparation time, giving fast responses and reproducible scores. Refreshing source data is
an explicit batch operation rather than an incidental API side effect.

## 4. Metrics and scoring

T-100 metrics use departures from the airport, avoiding arrival/departure double counting.
They include rolling-12-month and previous-period passengers and performed departures,
passenger and flight growth, seats, passenger load factor, and long-haul departure share.

On-Time metrics are:

- departure-delay rate: departures at least 15 minutes late divided by departures with a
  reported `DepDel15` value;
- mean taxi-out minutes across departures with a reported `TaxiOut` value; and
- cancellation rate, retained as descriptive metadata but excluded from scoring.

Raw scoring inputs are converted to empirical midrank percentiles from 0 to 1. Airports
are ordered by each input; tied observations receive the average of their zero-based ranks,
divided by `n - 1`. This avoids arbitrary size-specific thresholds and makes ties behave
consistently.

The fixed national comparison universe contains US airports in the prepared datasets with
non-null passenger volume, passenger growth, and load factor, plus at least 1,000 covered
flights for each congestion proxy. Regional rankings use scores from this same national
universe rather than recalculating local percentiles.

```text
Demand Strength =
    40% passenger-volume percentile
  + 60% passenger-growth percentile

Congestion Pressure =
    50% departure-delay percentile
  + 50% taxi-out percentile

Infrastructure Pressure =
    40% load-factor percentile
  + 60% congestion-pressure percentile

Expansion Opportunity Score =
    100 * sqrt(Demand Strength * Infrastructure Pressure)
```

Component scores are retained to four decimal places and the final score is rounded to a
whole number. Any missing required input produces a null score with
`score_status = "insufficient_data"`; weights are not silently redistributed. Rankings sort
complete scores descending, using IATA code as a deterministic tie-breaker.

## 5. Agent design

The LLM handles natural-language interpretation, tool selection, follow-up context, and
concise explanation only. Deterministic Python services remain authoritative for metrics,
differences, scores, and ranking order.

Available tools are:

- `analyze_airport(iata_code)`: complete prepared metrics, percentiles, components, score,
  assumptions, limitations, period, and sources;
- `compare_airports(iata_codes)`: comparable analyses plus deterministic congestion
  differences for two to ten airports;
- `rank_airports(region, limit)`: deterministic regional ranking; the implemented region is
  `US-NE` (CT, ME, MA, NH, RI, and VT); and
- `get_airport_metrics(iata_code)`: descriptive T-100 metrics, including long-haul share.

Tool definitions use strict JSON schemas. Pydantic validates IATA codes, list sizes,
uniqueness, supported regions, and ranking limits. Unknown airports, invalid arguments,
missing artifacts, and provider failures are returned as safe structured errors rather than
stack traces. Tool invocations are logged. The orchestration loop allows at most three tool
rounds and returns a bounded failure message if the model continues requesting tools.

The system prompt prohibits invented metrics, model-generated scoring or rankings, and
claims of actual unmet demand or causality. It also requires the model to distinguish
operational proxies from direct infrastructure-capacity measurements.

## 6. Assumptions and limitations

- Long-haul is defined by the product as a performed departing segment of at least 1,500
  statute miles. It is not a BTS definition.
- Departure delay and taxi-out are congestion-pressure proxies, not direct measurements of
  terminal or runway capacity. Weather, airline operations, airspace, and downstream
  disruption may affect both.
- Cancellation rate is descriptive only and is not a score input.
- Congestion scoring requires at least 1,000 covered flights for both delay and taxi-out.
- Reporting Carrier On-Time data does not cover every carrier, airport operation, or flight.
- The score is a screening indicator, not expected ROI or a capital recommendation.
- Growth percentiles can favor a small airport with a low prior-year base. This can cause an
  airport such as BGR to rank above BOS despite much lower absolute volume. The volume
  component moderates but does not eliminate this small-base effect.
- Negative growth is valid and retained. Extreme growth can be statistically valid while
  still requiring analyst interpretation.
- True unmet demand cannot be measured directly from these datasets. They do not observe
  passengers who could not travel, suppressed demand, terminal design capacity, gate
  availability, project cost, or the causal reason for delays.
- OurAirports is community-maintained metadata rather than an authoritative operational
  source, and its availability affects airport identity lookups.

## 7. Key design decisions and tradeoffs

The implementation optimizes for a credible, reviewable vertical slice:

- **No RAG:** the task uses structured, prepared metrics rather than an unstructured document
  corpus. Retrieval would add complexity without improving score correctness.
- **No database:** derived artifacts are small, read-only, reproducible, and loaded quickly.
  A database would add migrations and operations before persistence is needed.
- **No LangChain or LangGraph:** four tools and a bounded loop are clearer in direct SDK code,
  reduce dependencies, and make orchestration easy to test.
- **No authentication:** this is a local take-home demonstration with no user-specific data or
  write operations.
- **No streaming:** responses are short and a simple loading state is sufficient. Non-streaming
  behavior keeps the API and UI smaller.
- **No frontend state library:** conversation history, loading, input, and error state fit in one
  React component and do not justify an additional abstraction.

## 8. Testing and validation

The repository has 16 passing pytest tests covering deterministic growth, load factor,
long-haul share, zero and missing denominators, empirical percentiles, midrank ties, score
calculation, insufficient-data behavior, ranking order, API behavior, client-managed chat
history, tool argument errors, the tool-round limit, tool-result handoff, and preservation of
the deterministic score through the agent wrapper. The React production build also passes.

OpenAI behavior is mocked in the automated suite, so tests require no API key and are
repeatable. Live OpenAI agent testing is a separate end-to-end smoke test with a configured
`OPENAI_API_KEY`; it should verify real tool selection, grounded explanations, and safe
handling of provider errors without being treated as a deterministic unit test.

The four assignment scenarios form the principal acceptance checks:

1. deterministic New England ranking and explanation of airport ordering;
2. LAX versus SNA congestion-proxy comparison;
3. ANC long-haul share using performed departing flights; and
4. SFO demand and infrastructure-pressure explanation that explicitly declines to infer true
   unmet demand.

A follow-up check sends prior user and assistant messages in `history` and verifies that the
agent resolves the new question while continuing to use deterministic tools. These scenario
checks complement—not replace—the automated calculation and API tests.
