"""Build the race map site (and optionally send the weekly email).

  python build.py --sample                       # preview with made-up steps
  python build.py --sample --today 2027-01-18 --email-preview
  python build.py                                # real data (needs the GitHub secrets as env vars)
  python build.py --send-email                   # also send the weekly email if it hasn't gone out yet
"""
import argparse
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from walkrace import email_report, health, race
from walkrace.route import Route, build_milestones

ROOT = Path(__file__).parent
SITE = ROOT / "site"
SENT_FILE = ROOT / "data" / "sent.json"


def env(name):
    v = os.environ.get(name, "").strip()
    if not v:
        sys.exit(f"Missing setting {name}. In GitHub it is a repository secret; locally set it as an environment variable.")
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true", help="use made-up steps instead of the Google Health API")
    ap.add_argument("--today", help="pretend today is this date (YYYY-MM-DD), for previews")
    ap.add_argument("--email-preview", action="store_true", help="write the weekly email to out/email.html")
    ap.add_argument("--send-email", action="store_true", help="send the weekly email if not already sent this week")
    ap.add_argument("--force-email", action="store_true", help="send the weekly email even if it was already sent")
    args = ap.parse_args()

    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    if os.environ.get("SITE_URL"):
        config["site_url"] = os.environ["SITE_URL"]
    tz = ZoneInfo(config["timezone"])
    today = dt.date.fromisoformat(args.today) if args.today else dt.datetime.now(tz).date()
    start = dt.date.fromisoformat(config["start_date"])

    route = Route.load(ROOT / "data" / "route.json")
    towns = json.loads((ROOT / "data" / "towns.json").read_text(encoding="utf-8"))
    milestones = build_milestones(route, towns)

    first = min(start, today - dt.timedelta(days=race.HISTORY_DAYS - 1))
    steps = {}
    if args.sample:
        for i, w in enumerate(config["walkers"]):
            steps[w["id"]] = health.sample_steps(first, today, seed=i + 1, mean=10800 - 900 * i)
    else:
        cid, secret = env("GOOGLE_CLIENT_ID"), env("GOOGLE_CLIENT_SECRET")
        for w in config["walkers"]:
            token = health.access_token(cid, secret, env(w["token_secret"]))
            steps[w["id"]] = health.daily_steps(token, first, today)
            print(f"{w['name']}: {len(steps[w['id']])} days of step data")

    state = race.compute(config, route, milestones, steps, today)

    if SITE.exists():
        shutil.rmtree(SITE)
    SITE.mkdir()
    shutil.copy(ROOT / "web" / "index.html", SITE / "index.html")
    shutil.copy(ROOT / "data" / "route.json", SITE / "route.json")
    (SITE / "data.json").write_text(json.dumps(state, separators=(",", ":")), encoding="utf-8")
    for w in state["walkers"]:
        print(f"{w['name']}: {w['distance_m']/1000:.1f} km ({w['pct']:.1f}%) — {w['where']}")
    print(f"Site written to {SITE}")

    if args.email_preview:
        subject, body, images = email_report.build_email(state, route)
        out = ROOT / "out"
        out.mkdir(exist_ok=True)
        for cid, data in images.items():
            (out / f"{cid}.png").write_bytes(data)
            body = body.replace(f"cid:{cid}", f"{cid}.png")
        (out / "email.html").write_text(f"<!-- Subject: {subject} -->\n" + body, encoding="utf-8")
        print(f"Email preview: {out / 'email.html'}\nSubject: {subject}")

    if args.send_email or args.force_email:
        sent = json.loads(SENT_FILE.read_text(encoding="utf-8")) if SENT_FILE.exists() else []
        ok, why = email_report.should_send(state, sent)
        if not ok and not args.force_email:
            print(f"Not sending the weekly email: {why}.")
            return
        subject, body, images = email_report.build_email(state, route)
        sender = env("GMAIL_ADDRESS")
        recipients = [r.strip() for r in env("EMAIL_TO").split(",") if r.strip()]
        msg = email_report.compose(subject, body, images, sender, recipients)
        email_report.send(msg, sender, env("GMAIL_APP_PASSWORD"))
        ws, _ = email_report.report_week(state)
        if ws.isoformat() not in sent:
            sent.append(ws.isoformat())
        SENT_FILE.write_text(json.dumps(sent, indent=1), encoding="utf-8")
        print(f"Sent weekly email to {len(recipients)} recipient(s): {subject}")


if __name__ == "__main__":
    main()
