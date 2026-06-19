"""Prompt 20 Step 2: empirically determine expected_route for golden_set.jsonl
candidate cases B1, B2, B5, B6, B7 via a fresh classify_query() call each.

B3, B4, B8, S4, S5 already confirmed fast_path via _prompt19d_rerank_check.py
(see _prompt19d_rerank_check_out.txt) using the same/equivalent queries.

Run: ./venv/Scripts/python.exe _prompt20_golden_set_routes.py
"""

from __future__ import annotations

import sys

sys.stdout.reconfigure(encoding="utf-8")

from dotenv import load_dotenv

load_dotenv()

from rag.router import classify_query

QUERIES = [
    ("B1", "What is the minimum effective outdoor airflow rate in AS 1668.2 Table A1?"),
    ("B2", "What face velocity does AS 1668.2 require for the capture device of a commercial kitchen exhaust hood?"),
    ("B5", "Under the NCC Queensland variations, what are the requirements for swimming pool water recirculation systems?"),
    ("B6", "For a Class 7a carpark building ventilated under AS 1668.2, what does NCC clause E2D12 require, and which AS 1668.2 airflow rate clause applies?"),
    ("B7", "What does the AIRAH Technical Handbook say about using preliminary cooling load check figures?"),
]


def main() -> None:
    for label, query in QUERIES:
        print(f"\n{'=' * 70}\n{label}\n{query}\n{'=' * 70}")
        decision = classify_query(query, "")
        print(f"route={decision.route} confidence={decision.confidence:.2f} "
              f"target_documents={decision.target_documents}")
        print(f"reason: {decision.reason}")


if __name__ == "__main__":
    main()
