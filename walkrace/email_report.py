"""The weekly email: a static snapshot (charts + map image) with links to the live map and Street View."""
import datetime as dt
import html
import io
import math
import smtplib
from email.message import EmailMessage

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.dates import DateFormatter, MonthLocator  # noqa: E402

from .race import week_start  # noqa: E402
from .route import SA_VIC_BORDER_LON  # noqa: E402

INK, INK2, MUTED, GRID, AXIS = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
MAJOR_TOWNS = {"Adelaide", "Murray Bridge", "Keith", "Bordertown", "Nhill",
               "Horsham", "Stawell", "Ararat", "Ballarat", "Melbourne"}
FONT = "font-family:system-ui,-apple-system,'Segoe UI',Helvetica,Arial,sans-serif;"


def _d(iso):
    return dt.date.fromisoformat(iso)


def _day(iso):
    return _d(iso).strftime("%a %d %b").replace(" 0", " ")


def _png(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=150, facecolor="white")
    plt.close(fig)
    return buf.getvalue()


def shared_ymax(walkers):
    """One y-axis top for every walker's chart, so the graphs compare at a glance."""
    top = max([v or 0 for w in walkers for _, v in w["history"]] + [1])
    return max(15000, math.ceil(top / 5000) * 5000)


def year_chart_png(w, start_date, ymax):
    days = [_d(d) for d, _ in w["history"]]
    vals = [v or 0 for _, v in w["history"]]
    race = [d >= _d(start_date) for d in days]
    fig, ax = plt.subplots(figsize=(6.4, 1.15))
    ax.bar([d for d, r in zip(days, race) if not r], [v for v, r in zip(vals, race) if not r],
           width=0.8, color=w["color"], alpha=0.35, linewidth=0)
    ax.bar([d for d, r in zip(days, race) if r], [v for v, r in zip(vals, race) if r],
           width=0.8, color=w["color"], linewidth=0)
    ax.set_ylim(0, ymax)
    every = 5000 if ymax <= 20000 else 10000
    ticks = list(range(every, ymax + 1, every))
    for t in ticks:
        ax.axhline(t, color=GRID, lw=0.8, zorder=0)
    ax.axvline(_d(start_date) - dt.timedelta(hours=12), color=INK2, lw=0.8, ls=(0, (3, 3)))
    ax.set_yticks(ticks)
    ax.set_yticklabels([f"{t // 1000}k" for t in ticks])
    ax.xaxis.set_major_locator(MonthLocator())
    ax.xaxis.set_major_formatter(DateFormatter("%b"))
    ax.tick_params(colors=MUTED, labelsize=7, length=0)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.set_xlim(days[0] - dt.timedelta(days=1), days[-1] + dt.timedelta(days=1))
    fig.subplots_adjust(left=0.05, right=0.995, top=0.95, bottom=0.2)
    return _png(fig)


def _draw_route(ax, route, state, lw_route, label_all, box=None):
    pts = route.sample(200)
    lat_mid = sum(p[0] for p in pts) / len(pts)
    ax.plot([p[1] for p in pts], [p[0] for p in pts], color="#6f6d66", alpha=0.35, lw=lw_route,
            solid_capstyle="round", zorder=1)
    cum = [0.0]
    for a, b in zip(pts, pts[1:]):
        from .route import haversine
        cum.append(cum[-1] + haversine(a, b))
    scale = state["total_m"] / cum[-1]
    ordered = sorted(state["walkers"], key=lambda w: -w["distance_m"])
    for k, w in enumerate(ordered):
        seg = [p for p, c in zip(pts, cum) if c * scale <= w["distance_m"]] + [(w["lat"], w["lon"])]
        ax.plot([p[1] for p in seg], [p[0] for p in seg], color=w["color"], lw=lw_route + (1.5 if k == 0 else -0.5),
                solid_capstyle="round", zorder=2 + k)
    for m in state["milestones"]:
        if m["kind"] in ("halfway",):
            continue
        if box and not (box[0] <= m["lon"] <= box[1] and box[2] <= m["lat"] <= box[3]):
            continue
        ax.scatter([m["lon"]], [m["lat"]], s=12 if m["kind"] != "finish" else 30,
                   color=MUTED if m["kind"] == "border" else INK, edgecolor="white", linewidth=0.6, zorder=5)
        if m["kind"] != "border" and (label_all or m["name"] in MAJOR_TOWNS):
            # Close-up labels sit up and to the right so the walker markers don't cover them.
            off, ha, va = ((6, 6), "left", "bottom") if box else ((0, -9), "center", "top")
            ax.annotate(m["name"], (m["lon"], m["lat"]), xytext=off, textcoords="offset points",
                        ha=ha, va=va, fontsize=6.5, color=INK2, zorder=12,
                        bbox=dict(boxstyle="round,pad=0.15", fc="white", ec="none", alpha=0.8) if box else None)
    ax.scatter([route.points[0][1]], [route.points[0][0]], s=30, color=INK, edgecolor="white", zorder=5)
    if not box:
        ax.annotate("Adelaide", (route.points[0][1], route.points[0][0]), xytext=(0, -9), textcoords="offset points",
                    ha="center", va="top", fontsize=6.5, color=INK2)
    for w in sorted(state["walkers"], key=lambda w: w["distance_m"]):
        ax.scatter([w["lon"]], [w["lat"]], s=240, color=w["color"], edgecolor="white", linewidth=2, zorder=10)
        ax.annotate(w["name"][:1], (w["lon"], w["lat"]), ha="center", va="center", fontsize=7.5,
                    color="white", fontweight="bold", zorder=11)
    ax.set_aspect(1 / math.cos(math.radians(lat_mid)))
    ax.set_xticks([])
    ax.set_yticks([])
    for s in ax.spines.values():
        s.set_color(GRID)


def map_png(route, state):
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.2, 3.3), gridspec_kw={"width_ratios": [1.8, 1]})
    _draw_route(ax1, route, state, 4, label_all=False)
    lats = [p[0] for p in route.points]
    ax1.plot([SA_VIC_BORDER_LON] * 2, [min(lats) - 0.3, max(lats) + 0.3], color=MUTED, lw=0.7, ls=(0, (4, 3)), zorder=0)
    ax1.text(SA_VIC_BORDER_LON + 0.05, max(lats) + 0.2, "VIC", fontsize=6.5, color=MUTED, va="top")
    ax1.text(SA_VIC_BORDER_LON - 0.05, max(lats) + 0.2, "SA", fontsize=6.5, color=MUTED, va="top", ha="right")
    ax1.set_xlim(min(p[1] for p in route.points) - 0.25, max(p[1] for p in route.points) + 0.25)
    ax1.set_ylim(min(lats) - 0.35, max(lats) + 0.3)
    ax1.set_title("The whole route", fontsize=8, color=INK2, loc="left")

    # Close-up around both walkers, padded so the next town is usually in frame.
    wl = [w["lat"] for w in state["walkers"]]
    wn = [w["lon"] for w in state["walkers"]]
    pad = 0.22
    box = [min(wn) - pad, max(wn) + pad, min(wl) - pad * 0.8, max(wl) + pad * 0.8]
    _draw_route(ax2, route, state, 5, label_all=True, box=box)
    ax2.set_xlim(box[0], box[1])
    ax2.set_ylim(box[2], box[3])
    ax2.set_title("Close-up", fontsize=8, color=INK2, loc="left")
    fig.subplots_adjust(left=0.01, right=0.99, top=0.92, bottom=0.02, wspace=0.05)
    return _png(fig)


def report_week(state, current=False):
    """The Monday-Sunday week this email covers: the current week when run on a Sunday (the
    normal Sunday 8pm send) or when `current` is set (test emails), otherwise the last complete week."""
    today = _d(state["today"])
    ws = week_start(today) if (current or today.weekday() == 6) else week_start(today) - dt.timedelta(days=7)
    return ws, ws + dt.timedelta(days=6)


def should_send(state, sent_weeks):
    ws, we = report_week(state)
    if we < _d(state["start_date"]):
        return False, "the race had not started in the week being reported"
    if ws.isoformat() in sent_weeks:
        return False, f"the email for the week of {ws} was already sent"
    if state["finish"] and _d(state["finish"]["date"]) < ws:
        return False, "the race finished before this week; the final email has already gone out"
    return True, ""


def build_email(state, route, current=False):
    ws, we = report_week(state, current)
    start = _d(state["start_date"])
    week_no = (ws - week_start(start)).days // 7 + 1
    walkers = state["walkers"]
    names = {w["id"]: w["name"] for w in walkers}
    wk = {w["id"]: next((x for x in w["weeks"] if x["start"] == ws.isoformat()), None) for w in walkers}

    if state["finish"]:
        winners = " & ".join(names[i] for i in state["finish"]["winners"])
        headline = f"🏁 {winners} reached Melbourne!"
    elif state["leader"]:
        headline = f"{names[state['leader']]} leads by {state['gap_m']/1000:.1f} km"
    else:
        headline = "Neck and neck!"
    subject = f"🚶 Adelaide → Melbourne · Week {week_no}: {headline}"

    images = {"map": map_png(route, state)}
    ymax = shared_ymax(walkers)
    for w in walkers:
        images["chart_" + w["id"]] = year_chart_png(w, state["start_date"], ymax)

    e = html.escape
    site = state.get("site_url") or ""

    def chip(w, size=22):
        return (f'<span style="display:inline-block;width:{size}px;height:{size}px;line-height:{size}px;border-radius:50%;'
                f'background:{w["color"]};color:#fff;text-align:center;font-weight:700;font-size:{size//2}px;">{e(w["name"][:1])}</span>')

    # Little year graphs up the top.
    charts = "".join(f"""
      <tr><td style="padding:6px 0 0;{FONT}font-size:13px;color:{INK};">{chip(w, 18)} <b>{e(w['name'])}</b>
        <span style="color:{MUTED};font-size:12px;"> daily steps, last 12 months, same scale for both (dashed line = race start)</span></td></tr>
      <tr><td><img src="cid:chart_{w['id']}" width="600" style="width:100%;max-width:600px;display:block;" alt="{e(w['name'])} daily steps chart"></td></tr>"""
                     for w in walkers)

    standings = ""
    for i, w in enumerate(sorted(walkers, key=lambda x: -x["distance_m"])):
        x = wk[w["id"]]
        standings += f"""
        <tr><td style="padding:12px 0;border-top:1px solid {GRID};{FONT}">
          <div style="font-size:16px;color:{INK};">{chip(w)} <b>{e(w['name'])}</b>
            <span style="color:{MUTED};font-size:13px;">{'· 1st' if i == 0 and state['leader'] else ''}</span></div>
          <div style="font-size:24px;font-weight:700;color:{INK};margin-top:4px;">{w['distance_m']/1000:.1f} km
            <span style="font-size:13px;font-weight:400;color:{INK2};">· {w['pct']:.1f}% · {w['to_go_m']/1000:.1f} km to go</span></div>
          <div style="height:6px;background:{GRID};border-radius:3px;margin:6px 0;">
            <div style="height:6px;width:{min(100, w['pct']):.1f}%;background:{w['color']};border-radius:3px;"></div></div>
          <div style="font-size:13px;color:{INK2};">{e(w['where'])}</div>
          <div style="font-size:13px;color:{INK2};margin-top:4px;">This week: <b style="color:{INK};">{(x['steps'] if x else 0):,}</b> steps
            ({(x['km'] if x else 0):.1f} km){f" · avg {round(x['steps']/x['days']):,}/day" if x else ''}</div>
          <div style="margin-top:6px;"><a href="{e(w['streetview_url'])}" style="color:#1c5cab;font-weight:600;font-size:13px;text-decoration:none;">📍 See exactly where {e(w['name'])} is in Street View →</a></div>
        </td></tr>"""

    # Towns passed this week.
    ms_rows = []
    for w in walkers:
        for m in w["milestones"]:
            if ws <= _d(m["date"]) <= we:
                ms_rows.append((m["date"], f"{chip(w, 16)} <b>{e(w['name'])}</b> passed <b>{e(m['name'])}</b> "
                                           f"<span style='color:{MUTED}'>on {_day(m['date'])}</span>"))
    ms_rows.sort()
    milestones_html = "<br>".join(r for _, r in ms_rows) or f"<span style='color:{MUTED}'>No new towns this week. Keep walking!</span>"

    # Daily best highlights.
    hl = []
    bests = [(x["best_steps"], w, x) for w in walkers if (x := wk[w["id"]])]
    if bests:
        top = max(bests, key=lambda b: b[0])
        hl.append(f"🏆 <b>Best day of the week:</b> {e(top[1]['name'])} with <b>{top[0]:,}</b> steps on {_day(top[2]['best_day'])}")
    for steps, w, x in bests:
        line = f"{chip(w, 16)} {e(w['name'])}'s best day: <b>{steps:,}</b> on {_day(x['best_day'])}"
        if w["best_day"] and w["best_day"]["date"] == x["best_day"] and len(w["weeks"]) > 1:
            line += " <b style='color:#006300'>· new race record!</b>"
        hl.append(line)
    week_totals = [(x["steps"], w) for w in walkers if (x := wk[w["id"]])]
    if len(week_totals) == 2 and week_totals[0][0] != week_totals[1][0]:
        a, b = sorted(week_totals, key=lambda t: -t[0])
        hl.append(f"📈 {e(a[1]['name'])} out-walked {e(b[1]['name'])} this week by <b>{a[0]-b[0]:,}</b> steps")
    highlights_html = "<br>".join(hl)

    finish_html = ""
    if state["finish"]:
        finish_html = (f'<tr><td style="padding:12px 14px;background:#fff7e0;border:1px solid #f0d58a;border-radius:10px;{FONT}'
                       f'font-size:16px;font-weight:700;">🏁 {e(headline[2:])} Finished on {_day(state["finish"]["date"])}. '
                       f'That\'s the end of the race — well walked, both of you!</td></tr><tr><td style="height:10px"></td></tr>')

    button = (f'<a href="{e(site)}" style="display:inline-block;background:{INK};color:#fff;text-decoration:none;'
              f'padding:11px 18px;border-radius:8px;font-weight:600;font-size:14px;">Open the interactive map →</a>') if site else ""

    body = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head><body style="margin:0;background:#f9f9f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f9f9f7;"><tr><td align="center" style="padding:20px 10px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:620px;background:#ffffff;border:1px solid #ecebe6;border-radius:14px;">
<tr><td style="padding:20px 20px 6px;{FONT}">
  <div style="font-size:12px;color:{MUTED};text-transform:uppercase;letter-spacing:.05em;">Week {week_no} · {_day(ws.isoformat())} – {_day(we.isoformat())}</div>
  <div style="font-size:22px;font-weight:700;color:{INK};margin-top:2px;">{e(state['title'])}</div>
  <div style="font-size:15px;color:{INK2};margin-top:2px;">{e(headline)}</div>
</td></tr>
<tr><td style="padding:0 20px;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{charts}</table></td></tr>
<tr><td style="padding:10px 20px 0;"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{finish_html}{standings}</table></td></tr>
<tr><td style="padding:6px 20px;">
  <a href="{e(site) or '#'}"><img src="cid:map" width="600" style="width:100%;max-width:600px;display:block;border-radius:8px;" alt="Map of both walkers on the route"></a>
</td></tr>
<tr><td style="padding:10px 20px;{FONT}font-size:14px;color:{INK};line-height:1.7;">
  <div style="font-size:12px;color:{MUTED};text-transform:uppercase;letter-spacing:.05em;">Towns passed this week</div>{milestones_html}
</td></tr>
<tr><td style="padding:6px 20px 10px;{FONT}font-size:14px;color:{INK};line-height:1.7;">
  <div style="font-size:12px;color:{MUTED};text-transform:uppercase;letter-spacing:.05em;">Daily best highlights</div>{highlights_html}
</td></tr>
<tr><td style="padding:8px 20px 22px;{FONT}">{button}
  <div style="font-size:11px;color:{MUTED};margin-top:12px;">Totals as of {_day(state['today'])}{' evening' if _d(state['today']).weekday() == 6 else ''} · steps × {state['stride_m']} m stride · {state['total_m']/1000:.0f} km route</div>
</td></tr>
</table></td></tr></table></body></html>"""
    return subject, body, images


def compose(subject, body, images, sender, recipients):
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = f"Walk Race <{sender}>"
    msg["To"] = ", ".join(recipients)
    msg.set_content("This email is best viewed in an email app that shows HTML. Open the interactive map for the latest standings.")
    msg.add_alternative(body, subtype="html")
    html_part = msg.get_payload()[1]
    for cid, data in images.items():
        html_part.add_related(data, maintype="image", subtype="png", cid=f"<{cid}>", filename=f"{cid}.png")
    return msg


def send(msg, sender, app_password):
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=60) as s:
        s.login(sender, app_password)
        s.send_message(msg)
