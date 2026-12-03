"""Reading daily step totals from the Google Health API (the successor to the Fitbit Web API)."""
import datetime as dt
import random

import requests

TOKEN_URL = "https://oauth2.googleapis.com/token"
DAILY_ROLLUP_URL = "https://health.googleapis.com/v4/users/me/dataTypes/steps/dataPoints:dailyRollUp"
SCOPE = "https://www.googleapis.com/auth/googlehealth.activity_and_fitness.readonly"
MAX_DAYS_PER_REQUEST = 90


class HealthApiError(RuntimeError):
    pass


def access_token(client_id, client_secret, refresh_token):
    r = requests.post(TOKEN_URL, data={
        "client_id": client_id,
        "client_secret": client_secret,
        "refresh_token": refresh_token,
        "grant_type": "refresh_token",
    }, timeout=30)
    if r.status_code != 200:
        # Never print the token itself, only Google's error code.
        try:
            err = r.json().get("error", r.status_code)
        except ValueError:
            err = r.status_code
        raise HealthApiError(f"Could not refresh Google access token ({err}). "
                             "If this says invalid_grant, that person needs to run authorize.py again.")
    return r.json()["access_token"]


def _civil(d):
    return {"date": {"year": d.year, "month": d.month, "day": d.day},
            "time": {"hours": 0, "minutes": 0, "seconds": 0, "nanos": 0}}


def daily_steps(token, first_day, last_day):
    """{date: steps} for each day in [first_day, last_day] that has data (local civil days)."""
    out = {}
    chunk_start = first_day
    while chunk_start <= last_day:
        chunk_end = min(chunk_start + dt.timedelta(days=MAX_DAYS_PER_REQUEST - 1), last_day)
        body = {
            "range": {"start": _civil(chunk_start), "end": _civil(chunk_end + dt.timedelta(days=1))},
            "windowSizeDays": 1,
            "pageSize": MAX_DAYS_PER_REQUEST,
        }
        while True:
            r = requests.post(DAILY_ROLLUP_URL, json=body,
                              headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                              timeout=60)
            if r.status_code != 200:
                raise HealthApiError(f"Google Health API returned {r.status_code}: {r.text[:300]}")
            payload = r.json()
            for p in payload.get("rollupDataPoints", []):
                steps = p.get("steps")
                if not steps or "countSum" not in steps:
                    continue  # no worn/manual data for that day
                d = p["civilStartTime"]["date"]
                out[dt.date(d["year"], d["month"], d["day"])] = int(steps["countSum"])
            if payload.get("nextPageToken"):
                body["pageToken"] = payload["nextPageToken"]
            else:
                break
        chunk_start = chunk_end + dt.timedelta(days=1)
    return out


def sample_steps(first_day, last_day, seed, mean=10500):
    """Made-up but realistic-looking steps, for previews without real accounts."""
    rng = random.Random(seed)
    out, d = {}, first_day
    while d <= last_day:
        weekend = d.weekday() >= 5
        base = mean * (1.15 if weekend else 0.95)
        out[d] = max(800, int(rng.gauss(base, 3200)))
        if rng.random() < 0.04:
            out[d] = int(out[d] * 1.9)  # the occasional big hike
        d += dt.timedelta(days=1)
    return out
