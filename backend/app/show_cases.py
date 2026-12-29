"""Prints every case and how far revenue moved.

python -m app.show_cases            questions and numbers only
python -m app.show_cases --answers  also shows the planted causes (spoilers)
"""
import argparse

from .db import admin_connection
from .metrics import compare


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--answers", action="store_true")
    args = parser.parse_args()
    with admin_connection() as conn:
        for case in conn.execute("SELECT * FROM catalog.cases ORDER BY case_id").fetchall():
            r = compare(conn, case)
            print(f"\n{case['case_id']}  {case['question']}")
            print(f"  net revenue INR {r['before']:,.0f} -> INR {r['after']:,.0f}  ({r['change_pct']:+.1f}%)")
            if args.answers:
                a = conn.execute("SELECT * FROM answer_key.answers WHERE case_id = %s", [case["case_id"]]).fetchone()
                print(f"  CAUSE [{a['cause_type']}] {a['cause']}")
                print(f"  EVIDENCE {a['evidence']}")
                for e in a["effects"]:
                    print(f"    {e['role']:<10} cost INR {e['lost_revenue_inr']:>10,.0f}  {e['description']}")


if __name__ == "__main__":
    main()
