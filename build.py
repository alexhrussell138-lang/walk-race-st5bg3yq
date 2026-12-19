"""Build the race map site (and optionally send the weekly email).

  python build.py --sample                       # preview with made-up steps
  python build.py --sample --today 2027-01-18 --email-preview
  python build.py                                # real data (needs the GitHub secrets as env vars)
  python build.py --send-email --send-towns      # what the schedule runs: weekly email (Sundays from 8pm,
                                                 # once) and town arrival emails (once per town per walker)
  python build.py --sample --today 2026-12-20 --town-preview   # preview a town arrival email
"""
import argparse
import datetime as dt
import json
import os
import shutil
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

from walkrace import email_report, health, race, town_email
from walkrace.route import Route, build_milestones

ROOT = Path(__file__).parent
SITE = ROOT / "site"
SENT_FILE = ROOT / "data" / "sent.json"            # weeks whose weekly email has gone out
TOWNS_SENT_FILE = ROOT / "data" / "towns_sent.json"  # towns each walker has been congratulated for
WEEKLY_SEND_HOUR = 20                              # Sunday 8pm, Adelaide time


def load_json(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else default


def mail_settings():
    sender = env("GMAIL_ADDRESS")
    recipients = [r.strip() for r in env("EMAIL_TO").split(",") if r.strip()]
    return sender, recipients, env("GMAIL_APP_PASSWORD")


def env(name):
    v = os.environ.get(name, "").strip()
    if not v:
        sys.exit(f"Missing setting {name}. In GitHub it is a repository secret; locally set it as an environment variable.")
    return v


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # emoji in subjects on Windows consoles
    ap = argparse.ArgumentParser()
    ap.add_argument("--sample", action="store_true", help="use made-up steps instead of the Google Health API")
    ap.add_argument("--today", help="pretend today is this date (YYYY-MM-DD), for previews")
    ap.add_argument("--email-preview", action="store_true", help="write the weekly email to out/email.html")
    ap.add_argument("--send-email", action="store_true",
                    help="send the weekly email if it's Sunday after 8pm Adelaide time and it hasn't gone out yet")
    ap.add_argument("--catch-up-email", action="store_true",
                    help="on Monday/Tuesday, send last week's email if Sunday's never went out")
    ap.add_argument("--email-now", action="store_true", help="send the weekly email now (still only once per week)")
    ap.add_argument("--force-email", action="store_true", help="send the weekly email even if it was already sent")
    ap.add_argument("--test-email", action="store_true",
                    help="send this week's email so far, marked [Test]; doesn't count as the week's real email")
    ap.add_argument("--send-towns", action="store_true", help="send congratulations emails for newly reached towns")
    ap.add_argument("--town-preview", action="store_true", help="write the latest town email to out/town_email.html")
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

    town_info = json.loads((ROOT / "data" / "town_info.json").read_text(encoding="utf-8"))

    if args.town_preview:
        recent = [(w, m) for w, m in town_email.new_arrivals(state, {})
                  if dt.date.fromisoformat(m["date"]) >= today - dt.timedelta(days=2)]
        if recent:
            subject, body = town_email.build_town_email(state, route, recent, town_info)
            out = ROOT / "out"
            out.mkdir(exist_ok=True)
            (out / "town_email.html").write_text(f"<!-- Subject: {subject} -->\n" + body, encoding="utf-8")
            print(f"Town email preview: {out / 'town_email.html'}\nSubject: {subject}")
        else:
            print("No towns reached in the last 3 days to preview.")

    if args.test_email:
        subject, body, images = email_report.build_email(state, route, current=True)
        sender, recipients, password = mail_settings()
        email_report.send(email_report.compose("[Test] " + subject, body, images, sender, recipients), sender, password)
        print(f"Sent test email to {len(recipients)} recipient(s): {subject}")

    # Town arrivals first, so a town reached on a Sunday is congratulated before the weekly wrap-up.
    # Each walker only gets congratulated for their own towns, at their own address.
    if args.send_towns:
        towns_sent = load_json(TOWNS_SENT_FILE, {})
        arrivals = town_email.new_arrivals(state, towns_sent)
        if not arrivals:
            print("No new towns reached.")
        for wcfg in config["walkers"]:
            mine = [(w, m) for w, m in arrivals if w["id"] == wcfg["id"]]
            if not mine:
                continue
            subject, body = town_email.build_town_email(state, route, mine, town_info)
            sender, everyone, password = mail_settings()
            own = os.environ.get(wcfg.get("email_secret", ""), "").strip()
            recipients = [own] if own else everyone  # until their own address is set, send to both
            email_report.send(email_report.compose(subject, body, {}, sender, recipients), sender, password)
            for w, m in mine:
                towns_sent.setdefault(w["id"], []).append(m["name"])
            TOWNS_SENT_FILE.write_text(json.dumps(towns_sent, indent=1), encoding="utf-8")
            print(f"Sent town email to {wcfg['name']}{'' if own else ' (no own address set, sent to both)'}: {subject}")

    if args.send_email or args.catch_up_email or args.email_now or args.force_email:
        now = dt.datetime.now(tz)
        manual = args.email_now or args.force_email
        # Normal send: Sunday from 8pm (weekly-email.yml). Catch-up: Monday or Tuesday, only if GitHub
        # dropped every Sunday run (walk.yml). The two never overlap, so nothing is sent twice.
        on_time = args.send_email and now.weekday() == 6 and now.hour >= WEEKLY_SEND_HOUR
        catch_up = args.catch_up_email and now.weekday() in (0, 1)
        if not (manual or on_time or catch_up):
            print(f"Not sending the weekly email: it goes out on Sundays from {WEEKLY_SEND_HOUR}:00 Adelaide time"
                  " (with a catch-up on Monday/Tuesday if Sunday's run was missed).")
            return
        sent = load_json(SENT_FILE, [])
        ok, why = email_report.should_send(state, sent)
        if not ok and not args.force_email:
            print(f"Not sending the weekly email: {why}.")
            return
        subject, body, images = email_report.build_email(state, route)
        sender, recipients, password = mail_settings()
        email_report.send(email_report.compose(subject, body, images, sender, recipients), sender, password)
        ws, _ = email_report.report_week(state)
        if ws.isoformat() not in sent:
            sent.append(ws.isoformat())
        SENT_FILE.write_text(json.dumps(sent, indent=1), encoding="utf-8")
        print(f"Sent weekly email to {len(recipients)} recipient(s): {subject}")


if __name__ == "__main__":
    main()
