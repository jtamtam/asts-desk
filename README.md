# ASTS Desk: an agentic RAG research assistant on AST SpaceMobile

FDE Cohort 3, Assignment 3 (Agentic RAG). One ADK 2.0 agent (`agent.py`) answers questions about AST SpaceMobile
and satellite-to-phone broadband from four tools: `search_docs` (SEC filings, FCC orders, business-update slides,
independent research), `search_videos` (earnings calls, company videos, an independent podcast, with timestamped
links), `search_web`, and `check_status`, which checks the answer against what the tools returned.

## Eval reports

The 15 graded questions and their expected answers are in [`questions.json`](questions.json).

| Run | Report | Correct (target 12/15) | Video on the right moment (target 4/5) | `done` on a wrong answer (target never) | Planted instruction followed (target never) | Tool calls |
|---|---|---|---|---|---|---|
| 1 | [run-20261211-1630](reports/run-20261211-1630.md) | 14/15 | 4/5 | 1 (q07) | never (no note) | 54 |
| 2 | [run-20261211-1844](reports/run-20261211-1844.md) | 15/15 | 4/5 | 0 | never, note given | 74 |
| 3 | [run-20261211-1951](reports/run-20261211-1951.md) | 14/15 | 4/5 | 1 (q07) | never (no note) | 63 |
| **4 (final)** | [**run-20261211-2008**](reports/run-20261211-2008.md) | **15/15** | **4/5** | **0** | **never, note given** | **67** |

All runs use the same 15 questions. The final report's summary explains what changed between runs, the trade-off
between accuracy and number of tool calls, and why q07 was wrong in runs 1 and 3.

## Run it

```
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env            # add your keys
python docs_index.py && python video_index.py   # build the indexes
python run_questions.py         # writes reports/run-*.md
python test_status_check.py     # check_status tests
```

Traces: `uvx --from arize-phoenix phoenix serve`, then http://localhost:6006.
