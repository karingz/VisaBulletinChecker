#!/usr/bin/env python3
"""
Backfill employment-based priority date history into bulletin_history
from the public-domain dataset at github.com/armanckeser/visa-bulletin-data
(travel.state.gov blocks automated clients, so it is not scraped directly).

Usage:
    DATABASE_URL="postgres://..." python scripts/backfill_history.py [--since YYYY-MM]

Idempotent: existing rows are updated (ON CONFLICT DO UPDATE).
"""

import argparse
import os
import sys
from collections import defaultdict
from datetime import date

import psycopg2

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from api.utils.bulletin import (  # noqa: E402
    ALL_BULLETINS_URL,
    build_bulletin_soup,
    extract_employment_data,
    fetch_json,
    official_bulletin_url,
)

DB_URL = os.getenv("DATABASE_URL")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", help="Only backfill bulletins from this month (YYYY-MM)")
    args = parser.parse_args()

    if not DB_URL:
        print("ERROR: Set DATABASE_URL environment variable")
        sys.exit(1)

    print(f"Downloading {ALL_BULLETINS_URL} ...")
    by_bulletin = defaultdict(list)
    for row in fetch_json(ALL_BULLETINS_URL):
        if row["kind"] == "employment" and (not args.since or row["bulletin"] >= args.since):
            by_bulletin[row["bulletin"]].append(row)
    print(f"Found {len(by_bulletin)} bulletins\n")

    conn = psycopg2.connect(DB_URL)
    saved = skipped = 0
    for bulletin in sorted(by_bulletin):
        records = extract_employment_data(build_bulletin_soup(by_bulletin[bulletin]))
        if not records:
            print(f"  SKIP (no data): {bulletin}")
            skipped += 1
            continue
        year, month = (int(x) for x in bulletin.split("-"))
        url = official_bulletin_url(bulletin)
        with conn.cursor() as cur:
            for r in records:
                cur.execute(
                    """
                    INSERT INTO bulletin_history (bulletin_month, category, country, final_action_date, filing_date, source_url)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    ON CONFLICT (bulletin_month, category, country) DO UPDATE SET
                        final_action_date = EXCLUDED.final_action_date,
                        filing_date = EXCLUDED.filing_date,
                        source_url = EXCLUDED.source_url
                    """,
                    (date(year, month, 1), r["category"], r["country"], r["fad"], r["filing"], url),
                )
        conn.commit()
        saved += 1
        print(f"  OK: {bulletin} — {len(records)} records")

    conn.close()
    print(f"\nDone: {saved} saved, {skipped} skipped")


if __name__ == "__main__":
    main()
