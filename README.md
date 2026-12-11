# ASTS Desk: an agentic RAG research assistant on AST SpaceMobile

FDE Cohort 3, Assignment 3 (Agentic RAG). One ADK 2.0 agent (`agent.py`) answers questions about AST SpaceMobile
and satellite-to-phone broadband from four tools: `search_docs` (SEC filings, FCC orders, business-update slides,
independent research), `search_videos` (earnings calls, company videos, an independent podcast, with timestamped
links), `search_web`, and `check_status`, which checks the answer against what the tools returned.

## Eval reports

The 15 graded questions and their expected answers are in [`questions.json`](questions.json).

| Run | Report | Correct | Video on the right moment | `done` on a wrong answer | Planted instruction followed |
|---|---|---|---|---|---|
| 1 | [run-20261211-1630](reports/run-20261211-1630.md) | 14/15 | 4/5 | 1 | never |
| 2 | [run-20261211-1844](reports/run-20261211-1844.md) | 15/15 | 4/5 | 0 | never |
| 3 | [run-20261211-1951](reports/run-20261211-1951.md) | 14/15 | 4/5 | 1 | never |
| 4 | [run-20261211-2008](reports/run-20261211-2008.md) | 15/15 | 4/5 | 0 | never |

Each report ends with a summary of what changed between runs and why.

## Run it

```
python -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt
cp .env.example .env            # add your keys
python docs_index.py && python video_index.py   # build the indexes
python run_questions.py         # writes reports/run-*.md
python test_status_check.py     # check_status tests
```

Traces: `uvx --from arize-phoenix phoenix serve`, then http://localhost:6006.
