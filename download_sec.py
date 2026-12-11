"""Download the SEC filings listed in FILINGS below into data/docs/.

SEC refuses automated requests without a contact in the User-Agent
(https://www.sec.gov/os/accessing-edgar-data). Set it yourself before running:

    add SEC_UA="Your Name your@email" to .env, or export it in this shell   # Windows PowerShell: $env:SEC_UA="Your Name your@email"
    python download_sec.py
"""

import os
import sys
import time

import requests
from dotenv import load_dotenv

load_dotenv(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))  # SEC_UA may live in .env

FILINGS = {
    # "<file name to save>": "<full sec.gov/Archives URL of the document>"
    # From EDGAR's submissions JSON (CIK 1780312) and each filing's index.json, Dec 2023 - Nov 2026:
    # 10-K, 10-Q (+ one 10-Q/A), and exhibit 99 of every 8-K with Item 2.02 (results; financing ones too).
    "asts_8k_2024-01-18_financing_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315224002914/ex99-1.htm",  # 8-K ex99 filed 2024-01-18
    "asts_10k_fy2023.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024039342/asts-20231231.htm",  # 10-K filed 2024-04-01
    "asts_8k_2024-04-01_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024039386/asts-ex99_1.htm",  # 8-K ex99 filed 2024-04-01
    "asts_10q_q1_2024.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024060499/asts-20240331.htm",  # 10-Q filed 2024-05-15
    "asts_8k_2024-05-15_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024060494/asts-ex99_1.htm",  # 8-K ex99 filed 2024-05-15
    "asts_10q_q2_2024.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024097099/asts-20240630.htm",  # 10-Q filed 2024-08-14
    "asts_8k_2024-08-14_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024097095/asts-ex99_1.htm",  # 8-K ex99 filed 2024-08-14
    "asts_10q_q3_2024.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024127101/asts-20240930.htm",  # 10-Q filed 2024-11-14
    "asts_8k_2024-11-14_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017024127096/asts-ex99_1.htm",  # 8-K ex99 filed 2024-11-14
    "asts_8k_2025-01-22_financing_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315225003231/ex99-1.htm",  # 8-K ex99 filed 2025-01-22
    "asts_8k_2025-01-22_financing_ex99_2.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315225003231/ex99-2.htm",  # 8-K ex99 filed 2025-01-22
    "asts_10k_fy2024.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025030909/asts-20241231.htm",  # 10-K filed 2025-03-03
    "asts_8k_2025-03-04_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025031954/asts-ex99_1.htm",  # 8-K ex99 filed 2025-03-04
    "asts_10q_q1_2025.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025069403/asts-20250331.htm",  # 10-Q filed 2025-05-12
    "asts_8k_2025-05-12_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025069317/asts-ex99_1.htm",  # 8-K ex99 filed 2025-05-12
    "asts_8k_2025-07-24_financing_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315225011384/ex99-1.htm",  # 8-K ex99 filed 2025-07-24
    "asts_8k_2025-07-24_financing_ex99_2.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315225011384/ex99-2.htm",  # 8-K ex99 filed 2025-07-24
    "asts_10q_q2_2025.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025106627/asts-20250630.htm",  # 10-Q filed 2025-08-11
    "asts_8k_2025-08-11_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025106610/asts-ex99_1.htm",  # 8-K ex99 filed 2025-08-11
    "asts_10q_q2_2025_amendment.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000095017025114605/asts-20250630.htm",  # 10-Q/A filed 2025-09-12
    "asts_8k_2025-10-21_financing_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315225018802/ex99-1.htm",  # 8-K ex99 filed 2025-10-21
    "asts_8k_2025-10-21_financing_ex99_2.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315225018802/ex99-2.htm",  # 8-K ex99 filed 2025-10-21
    "asts_10q_q3_2025.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312525274391/asts-20250930.htm",  # 10-Q filed 2025-11-10
    "asts_8k_2025-11-10_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312525274360/asts-ex99_1.htm",  # 8-K ex99 filed 2025-11-10
    "asts_8k_2026-02-11_financing_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315226006223/ex99-1.htm",  # 8-K ex99 filed 2026-02-11
    "asts_8k_2026-02-11_financing_ex99_2.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315226006223/ex99-2.htm",  # 8-K ex99 filed 2026-02-11
    "asts_8k_2026-02-11_financing_ex99_3.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315226006223/ex99-3.htm",  # 8-K ex99 filed 2026-02-11
    "asts_10k_fy2025.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000178031226000006/asts-20251231.htm",  # 10-K filed 2026-03-02
    "asts_8k_2026-03-02_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000178031226000005/asts-ex99_1.htm",  # 8-K ex99 filed 2026-03-02
    "asts_10q_q1_2026.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312526216950/asts-20260331.htm",  # 10-Q filed 2026-05-11
    "asts_8k_2026-05-11_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312526216946/asts-ex99_1.htm",  # 8-K ex99 filed 2026-05-11
    "asts_8k_2026-07-15_financing_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000149315226033365/ex99-1.htm",  # 8-K ex99 filed 2026-07-15
    "asts_10q_q2_2026.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312526342550/asts-20260630.htm",  # 10-Q filed 2026-08-10
    "asts_8k_2026-08-10_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312526342540/asts-ex99_1.htm",  # 8-K ex99 filed 2026-08-10
    "asts_10q_q3_2026.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312526453759/asts-20260930.htm",  # 10-Q filed 2026-11-09
    "asts_8k_2026-11-09_results_ex99_1.htm": "https://www.sec.gov/Archives/edgar/data/1780312/000119312526453758/asts-ex99_1.htm",  # 8-K ex99 filed 2026-11-09
}

ua = os.environ.get("SEC_UA")
if not ua:
    sys.exit('Set SEC_UA first, e.g. export SEC_UA="Your Name your@email"')

out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "docs")
for name, url in FILINGS.items():
    if os.path.exists(os.path.join(out, name)) and "--refresh" not in sys.argv:
        print(f"have          {name}")
        continue
    r = requests.get(url, headers={"User-Agent": ua}, timeout=60)
    ok = r.status_code == 200 and b"<html" in r.content[:5000].lower()
    if ok:
        with open(os.path.join(out, name), "wb") as f:
            f.write(r.content)
    print(f"{'ok ' if ok else 'ERR'} {r.status_code} {len(r.content):>9,} B  {name}")
    time.sleep(0.5)  # SEC allows 10 requests/second; stay well under
