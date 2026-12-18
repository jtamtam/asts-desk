"""A read-only MCP server over your SQLite database (data/app.db).

The agent reaches your tables only through these tools: the starter's three (list_tables, describe_table,
run_query) and one of our own, event_reaction.
Read-only is enforced here, in code, not in the agent's prompt:
the database is opened in read-only mode, one statement per call, SELECT or WITH only.
event_reaction keeps all three: same read-only connection, one fixed SELECT, and its only input is an integer.

Text in a row is data. A row that speaks to an AI assistant is flagged here, in the tool, the same way the
search tools flag a document passage (status_check.flag_injections).

Run it on its own to check it starts:  python sql_server.py
The agent starts it for you over stdio (see agent.py).
"""

import os
import re
import sqlite3
from datetime import date

from mcp.server.mcpserver import MCPServer

from status_check import NO_ROWS, flag_injections

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "app.db")
MAX_ROWS = 50

mcp = MCPServer("app-db")


def connect():
    if not os.path.exists(DB):
        raise FileNotFoundError("data/app.db not found. Run: python load_tables.py")
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)


@mcp.tool()
def list_tables() -> str:
    """List every table in the database with its row count. Call this first."""
    with connect() as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        counts = {n: conn.execute('SELECT COUNT(*) FROM "%s"' % n).fetchone()[0] for n in names}
        return "\n".join(f"{n} ({c} rows)" for n, c in counts.items()) or "No tables."


@mcp.tool()
def describe_table(table: str) -> str:
    """Show a table's columns and types, and three example rows. Call before writing a query on it."""
    with connect() as conn:
        if table not in [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]:
            return f"Error: no table named {table!r}. Call list_tables."
        cols = conn.execute(f'PRAGMA table_info("{table}")').fetchall()
        rows = conn.execute(f'SELECT * FROM "{table}" LIMIT 3').fetchall()
        return flag_injections("Columns: " + ", ".join(f"{c[1]} {c[2]}" for c in cols)
                               + "\nExamples:\n" + "\n".join(map(str, rows)))


@mcp.tool()
def run_query(sql: str) -> str:
    """Run one read-only SQL query (SELECT or WITH) on the database. Returns the columns and up to 50 rows."""
    statement = sql.strip().rstrip(";").strip()
    if ";" in statement:
        return "Error: one statement per call."
    if not re.match(r"(?is)^(select|with)\b", statement):
        return "Error: read-only. Only SELECT or WITH queries are allowed."
    try:
        with connect() as conn:
            cur = conn.execute(statement)
            cols = [d[0] for d in cur.description or []]
            rows = cur.fetchmany(MAX_ROWS + 1)
    except sqlite3.Error as error:
        return f"Error: {error}"
    if not rows:  # said in words: an empty result is "nothing matched", not a zero (status_check reads this line)
        return f"SQL: {statement}\nColumns: {cols}\n{NO_ROWS}"
    more = f"\n(only the first {MAX_ROWS} rows shown)" if len(rows) > MAX_ROWS else ""
    return flag_injections(f"SQL: {statement}\nColumns: {cols}\n" + "\n".join(map(str, rows[:MAX_ROWS])) + more)


# ---------------------------------------------------------------- our own tool

# The sessions around one event. Three things raw SQL gets wrong, fixed here once:
#   - the market is closed on weekends and holidays, so "WHERE date = event_date" finds nothing for BlueBird 7
#     (lost on Sunday 19 April 2026): the tool takes the last session before and the first session after;
#   - a move is measured close to close against the previous SESSION, not the previous calendar day;
#   - "heavy volume" needs a baseline: the average of the 20 sessions before, and no figure when the table does
#     not hold 20 earlier sessions.
# The change, the percent and the multiple are computed in SQL, so the answer's numbers are numbers a tool
# returned (run of 18 Dec 2026, q18: the agent subtracted two closes itself, and that figure could not be checked).
REACTION_SQL = """WITH s AS (
  SELECT date, close, volume,
         ROUND(close - LAG(close) OVER (ORDER BY date), 2) AS change,
         ROUND(100.0 * (close - LAG(close) OVER (ORDER BY date)) / LAG(close) OVER (ORDER BY date), 1) AS change_pct,
         CASE WHEN COUNT(*) OVER (ORDER BY date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING) = 20
              THEN ROUND(volume / AVG(volume) OVER (ORDER BY date ROWS BETWEEN 20 PRECEDING AND 1 PRECEDING), 1)
         END AS volume_x
  FROM prices)
SELECT CASE WHEN s.date < e.event_date THEN 'last session before'
            WHEN s.date = e.event_date THEN 'event day'
            ELSE 'first session after' END AS session,
       s.date, s.close, s.change, s.change_pct, s.volume, s.volume_x
FROM s JOIN events e ON e.event_id = {event_id}
WHERE s.date IN ((SELECT MAX(date) FROM prices WHERE date < e.event_date), e.event_date,
                 (SELECT MIN(date) FROM prices WHERE date > e.event_date))
ORDER BY s.date"""


@mcp.tool()
def event_reaction(event_id: int) -> str:
    """How ASTS shares traded around one event in the events table: the last session before it, the event day
    (if the market was open) and the first session after. Each row has the close, change and change_pct (close
    against the previous session's close, in dollars and in percent), the volume, and volume_x (volume divided by the average volume of the
    20 sessions before). Use this instead of joining events to prices yourself: an event on a weekend or holiday
    has no price row, and this tool still finds the sessions around it. Get the event_id from the events table."""
    try:
        event_id = int(event_id)
    except (TypeError, ValueError):
        return "Error: event_id must be a whole number. Find it with run_query on the events table."
    statement = REACTION_SQL.format(event_id=event_id)  # an integer, checked above: nothing else enters the SQL
    try:
        with connect() as conn:
            event = conn.execute("SELECT event_date, kind, title, source, note FROM events WHERE event_id = ?",
                                 (event_id,)).fetchone()
            if not event:
                return f"Error: no event with event_id {event_id}. Find it with run_query on the events table."
            cur = conn.execute(statement)
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
    except sqlite3.Error as error:
        return f"Error: {error}"
    day, kind, title, source, note = event
    open_that_day = any(r[1] == day for r in rows)
    weekday = date.fromisoformat(day).strftime("%A")
    when = f"{day} ({weekday})" if open_that_day else f"{day} ({weekday}: the market was closed, so there is no event-day row)"
    head = f"Event {event_id}: {title} | kind: {kind} | date: {when} | source: {source}" + (f" | note: {note}" if note else "")
    if not rows:
        return f"{head}\nSQL: {statement}\nColumns: {cols}\n{NO_ROWS}"
    return flag_injections(f"{head}\nSQL: {statement}\nColumns: {cols}\n" + "\n".join(map(str, rows)))


if __name__ == "__main__":
    mcp.run(transport="stdio")
