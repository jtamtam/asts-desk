"""Turn a Nasdaq "Historical Data" download for ASTS into data/tables/prices.csv.

    python prices_csv.py ~/Downloads/HistoricalData_xxx.csv

Source: nasdaq.com > ASTS > Historical Data > Download. The download has dates as MM/DD/YYYY, prices with a
"$" and the newest day first. The table has ISO dates (so they sort and compare as text in SQLite), plain
numbers and the oldest day first. Days before FROM are left out: the documents and calls start in 2024, and
the 2019-2020 rows are the pre-merger shell company, with days of no trading (volume "N/A").
Then run: python load_tables.py
"""

import csv
import os
import sys
from datetime import datetime

FROM = "2024-01-01"
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tables", "prices.csv")

if len(sys.argv) != 2:
    sys.exit(__doc__)
rows = []
with open(sys.argv[1], newline="", encoding="utf-8-sig") as f:
    for r in csv.DictReader(f):
        day = datetime.strptime(r["Date"], "%m/%d/%Y").strftime("%Y-%m-%d")
        if day < FROM:
            continue
        price = lambda key: format(float(r[key].replace("$", "").replace(",", "")), "g")
        rows.append([day, price("Open"), price("High"), price("Low"), price("Close/Last"), int(r["Volume"])])
rows.sort()
if len({r[0] for r in rows}) != len(rows):
    sys.exit("The download has the same day twice: not written.")
os.makedirs(os.path.dirname(OUT), exist_ok=True)
with open(OUT, "w", newline="", encoding="utf-8") as f:
    writer = csv.writer(f)
    writer.writerow(["date", "open", "high", "low", "close", "volume"])
    writer.writerows(rows)
print(f"Wrote {OUT}: {len(rows)} trading days, {rows[0][0]} to {rows[-1][0]}")
