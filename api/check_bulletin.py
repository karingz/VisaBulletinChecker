import os
from flask import Flask, request
from datetime import date
from api.utils.bulletin import run_check, fetch_records_for_months, official_bulletin_url
from api.utils.db import get_cached_bulletin, save_cached_bulletin, save_bulletin_history, get_bulletin_history
from api.utils.subscription import load_subscriptions, save_subscriptions
from api.utils.email import send_email

CRON_SECRET = os.getenv("CRON_SECRET")

app = Flask(__name__)

def fill_history_gaps(current, lookback_months=12):
    """Save any bulletins missing from history in the year before `current`
    (e.g. months skipped while the check was failing)."""
    saved = {h["bulletin_month"] for h in get_bulletin_history()}
    missing = []
    y, m = current.year, current.month
    for _ in range(lookback_months):
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
        if date(y, m, 1) not in saved:
            missing.append(f"{y}-{m:02d}")
    if not missing:
        return
    for bulletin, records in fetch_records_for_months(missing).items():
        year, month = (int(x) for x in bulletin.split("-"))
        save_bulletin_history(date(year, month, 1), records, official_bulletin_url(bulletin))

@app.route("/api/check_bulletin", methods=["GET"])
def check_bulletin():
    token = request.headers.get("Authorization", "").replace("Bearer ", "")
    if not CRON_SECRET or token != CRON_SECRET:
        return {"statusCode": 401, "body": "Unauthorized"}, 401
    # Check what's currently cached
    cache = get_cached_bulletin()
    cached_month = cache["bulletin_month"] if cache else None

    # Scrape fresh
    result, bulletin_month, records, bulletin_url = run_check(return_month=True, return_eb2=True)
    if not bulletin_month:
        import re
        detail = re.sub(r"<[^>]+>", "", result).replace("❌", "").strip()
        return {"statusCode": 500, "body": {"error": "Failed to fetch bulletin", "detail": detail}}, 500

    # Update cache
    save_cached_bulletin(result, bulletin_month)

    # Save employment history for all categories/countries
    if records is not None and bulletin_month:
        try:
            from datetime import datetime as dt
            parts = bulletin_month.split("-")
            bm_date = dt.strptime(f"{parts[1]} {parts[0]}", "%B %Y").date()
            save_bulletin_history(bm_date, records, bulletin_url)
            fill_history_gaps(bm_date)
        except Exception:
            pass

    # Only send emails if the bulletin month has changed from the cache
    if cached_month == bulletin_month:
        return {
            "statusCode": 200,
            "body": {
                "bulletin_month": bulletin_month,
                "status": "no change",
            }
        }

    # New bulletin detected — notify subscribers
    subscriptions = load_subscriptions()
    sent = 0
    failed = 0
    for subscription in subscriptions:
        email = subscription["email"]
        last_sent_month = subscription["last_sent_month"]

        if last_sent_month != bulletin_month:
            subject = f"Visa Bulletin for {bulletin_month}"
            if not send_email(email, subject, result, bulletin_month):
                failed += 1
            else:
                save_subscriptions({"emails": [email], "last_sent_month": bulletin_month})
                sent += 1

    return {
        "statusCode": 200,
        "body": {
            "bulletin_month": bulletin_month,
            "status": "new bulletin",
            "emails_sent": sent,
            "emails_failed": failed,
        }
    }
