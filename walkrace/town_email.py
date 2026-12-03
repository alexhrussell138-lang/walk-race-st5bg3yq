"""'Congratulations, you reached X!' emails, sent when either walker passes a new town."""
import html
import urllib.parse

from .email_report import FONT, GRID, INK, INK2, MUTED, _day
from .race import streetview_url

TOWN_KINDS = ("town", "finish", "border", "halfway")


def new_arrivals(state, sent):
    """Milestones each walker has passed that haven't been emailed yet, oldest first.
    `sent` is {walker_id: [milestone names already emailed]}."""
    out = []
    for w in state["walkers"]:
        done = set(sent.get(w["id"], []))
        for m in w["milestones"]:
            if m["kind"] in TOWN_KINDS and m["name"] not in done:
                out.append((m["date"], w, m))
    out.sort(key=lambda x: (x[0], x[2]["name"]))
    return [(w, m) for _, w, m in out]


def _milestone(state, name):
    return next(m for m in state["milestones"] if m["name"] == name)


def _next_town(state, after_m):
    return next((m for m in state["milestones"]
                 if m["dist_m"] > after_m + 1 and m["kind"] in ("town", "finish")), None)


def subject_for(arrivals, state):
    if any(m["kind"] == "finish" for _, m in arrivals):
        w = next(w for w, m in arrivals if m["kind"] == "finish")
        return f"🏁 {w['name']} made it to Melbourne!"
    by_walker = {}
    for w, m in arrivals:
        by_walker.setdefault(w["name"], []).append(m["name"])
    parts = [f"{name} reached {' & '.join(towns)}" for name, towns in by_walker.items()]
    return "🎉 " + " · ".join(parts) + "!"


def build_town_email(state, route, arrivals, info):
    e = html.escape
    site = state.get("site_url") or ""
    sections = []
    for w, m in arrivals:
        ms = _milestone(state, m["name"])
        others = [o for o in state["walkers"] if o["id"] != w["id"]]
        rivalry = []
        for o in others:
            o_hit = next((x for x in o["milestones"] if x["name"] == m["name"]), None)
            if o_hit and o_hit["date"] < m["date"]:
                rivalry.append(f"{e(o['name'])} got here first, on {_day(o_hit['date'])}.")
            elif o_hit and o_hit["date"] == m["date"]:
                rivalry.append(f"{e(o['name'])} got here the same day!")
            elif o_hit:
                rivalry.append(f"You beat {e(o['name'])} here!")
            else:
                gap = (ms["dist_m"] - o["distance_m"]) / 1000
                rivalry.append(f"{e(o['name'])} is still {gap:.1f} km back.")

        t = info.get(m["name"], {})
        lat, lon, heading = route.position(ms["dist_m"])
        sv = streetview_url(lat, lon, heading)
        wiki = "https://en.wikipedia.org/wiki/Special:Search?" + urllib.parse.urlencode({"search": m["name"] + (" Victoria" if lon > 140.97 else " South Australia")})
        nxt = _next_town(state, ms["dist_m"])
        pct = 100 * ms["dist_m"] / state["total_m"]

        if m["kind"] == "finish":
            heading_txt = f"🏁 {e(w['name'])} reached Melbourne!"
        elif m["kind"] == "border":
            heading_txt = f"🎉 {e(w['name'])} crossed into Victoria!"
        elif m["kind"] == "halfway":
            heading_txt = f"🎉 {e(w['name'])} is halfway to Melbourne!"
        else:
            heading_txt = f"🎉 Congratulations {e(w['name'])}, you reached {e(m['name'])}!"

        def bullets(items):
            return "".join(f"<li style='margin:3px 0;'>{e(x)}</li>" for x in items)

        label = f"font-size:12px;color:{MUTED};text-transform:uppercase;letter-spacing:.05em;margin-top:14px;"
        body = f"""
<tr><td style="padding:18px 20px 6px;{FONT}border-top:4px solid {w['color']};">
  <div style="font-size:21px;font-weight:700;color:{INK};">{heading_txt}</div>
  <div style="font-size:14px;color:{INK2};margin-top:4px;">{_day(m['date'])} · {ms['dist_m']/1000:.1f} km from Adelaide · {pct:.0f}% of the way</div>
  <div style="font-size:14px;color:{INK2};margin-top:2px;">{' '.join(rivalry)}</div>
</td></tr>
<tr><td style="padding:4px 20px 14px;{FONT}font-size:14px;color:{INK};line-height:1.55;">
  {f'<div style="{label}">Population</div><div>{e(t["population"])}</div>' if t.get('population') else ''}
  {f'<div style="{label}">A brief history</div><div>{e(t["history"])}</div>' if t.get('history') else ''}
  {f'<div style="{label}">Things to do</div><ul style="margin:4px 0 0;padding-left:20px;">{bullets(t["things_to_do"])}</ul>' if t.get('things_to_do') else ''}
  {f'<div style="{label}">Fun facts</div><ul style="margin:4px 0 0;padding-left:20px;">{bullets(t["fun_facts"])}</ul>' if t.get('fun_facts') else ''}
  <div style="margin-top:14px;">
    <a href="{e(sv)}" style="color:#1c5cab;font-weight:600;text-decoration:none;">📍 Look around {e(m['name'])} in Street View →</a><br>
    <a href="{e(wiki)}" style="color:#1c5cab;text-decoration:none;font-size:13px;">Read more on Wikipedia →</a>
  </div>
  {f'<div style="margin-top:12px;padding-top:10px;border-top:1px solid {GRID};color:{INK2};">Next stop: <b style="color:{INK};">{e(nxt["name"])}</b>, {(nxt["dist_m"]-ms["dist_m"])/1000:.1f} km on (about {round((nxt["dist_m"]-ms["dist_m"])/state["stride_m"], -2):,.0f} steps).</div>' if nxt and m['kind'] != 'finish' else ''}
</td></tr>"""
        sections.append(body)

    button = (f'<a href="{e(site)}" style="display:inline-block;background:{INK};color:#fff;text-decoration:none;'
              f'padding:11px 18px;border-radius:8px;font-weight:600;font-size:14px;">See the race map →</a>') if site else ""
    html_body = f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head>
<body style="margin:0;background:#f9f9f7;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#f9f9f7;"><tr><td align="center" style="padding:20px 10px;">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:620px;background:#ffffff;border:1px solid #ecebe6;border-radius:14px;overflow:hidden;">
{''.join(sections)}
<tr><td style="padding:8px 20px 22px;{FONT}">{button}
  <div style="font-size:11px;color:{MUTED};margin-top:12px;">{e(state['title'])} · town facts from Wikipedia and the 2021 census</div>
</td></tr>
</table></td></tr></table></body></html>"""
    return subject_for(arrivals, state), html_body
