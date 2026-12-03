"""Turns daily steps into race positions, weekly totals, milestones and highlights."""
import datetime as dt

HISTORY_DAYS = 365


def week_start(d):
    return d - dt.timedelta(days=d.weekday())  # Monday


def daterange(a, b):
    d = a
    while d <= b:
        yield d
        d += dt.timedelta(days=1)


def streetview_url(lat, lon, heading):
    return ("https://www.google.com/maps/@?api=1&map_action=pano"
            f"&viewpoint={lat:.6f},{lon:.6f}&heading={heading:.0f}&pitch=0&fov=90")


def maps_url(lat, lon):
    return f"https://www.google.com/maps/search/?api=1&query={lat:.6f},{lon:.6f}"


def where_text(dist, milestones, total):
    towns = [m for m in milestones if m["kind"] in ("town", "finish")]
    if dist >= total:
        return "Arrived in Melbourne"
    prev = next((m for m in reversed(towns) if m["dist_m"] <= dist), None)
    nxt = next((m for m in towns if m["dist_m"] > dist), None)
    parts = []
    parts.append(f"{(dist - prev['dist_m'])/1000:.1f} km past {prev['name']}" if prev else
                 f"{dist/1000:.1f} km out of Adelaide")
    if nxt:
        parts.append(f"{(nxt['dist_m'] - dist)/1000:.1f} km to {nxt['name']}")
    return " · ".join(parts)


def compute(config, route, milestones, steps_by_walker, today):
    start = dt.date.fromisoformat(config["start_date"])
    stride = config["stride_m"]
    total = route.total
    walkers_cfg = config["walkers"]

    # Walk day by day to find each person's cumulative distance and whether anyone has finished.
    cumdist = {w["id"]: {} for w in walkers_cfg}
    running = {w["id"]: 0.0 for w in walkers_cfg}
    finish = None
    for d in daterange(start, today):
        for w in walkers_cfg:
            running[w["id"]] += steps_by_walker[w["id"]].get(d, 0) * stride
            cumdist[w["id"]][d] = running[w["id"]]
        done = [w["id"] for w in walkers_cfg if running[w["id"]] >= total]
        if done:
            best = max(running[i] for i in done)
            finish = {"date": d.isoformat(), "winners": [i for i in done if running[i] == best]}
            break
    end_day = dt.date.fromisoformat(finish["date"]) if finish else today

    walkers = []
    for w in walkers_cfg:
        wid = w["id"]
        steps = steps_by_walker[wid]
        race_days = [d for d in daterange(start, end_day)] if end_day >= start else []
        race_steps = sum(steps.get(d, 0) for d in race_days)
        dist = min(race_steps * stride, total)
        lat, lon, heading = route.position(dist)

        passed = []
        for m in milestones:
            hit = next((d for d in race_days if cumdist[wid].get(d, 0) >= m["dist_m"]), None)
            if hit:
                passed.append({"name": m["name"], "kind": m["kind"], "date": hit.isoformat()})

        weeks = []
        if race_days:
            ws = week_start(start)
            while ws <= end_day:
                days = [d for d in daterange(max(ws, start), min(ws + dt.timedelta(days=6), end_day))]
                wk_steps = [steps.get(d, 0) for d in days]
                best_i = max(range(len(days)), key=lambda i: wk_steps[i])
                weeks.append({
                    "start": ws.isoformat(),
                    "end": (ws + dt.timedelta(days=6)).isoformat(),
                    "steps": sum(wk_steps),
                    "km": round(sum(wk_steps) * stride / 1000, 2),
                    "days": len(days),
                    "best_day": days[best_i].isoformat(),
                    "best_steps": wk_steps[best_i],
                    "daily": [[d.isoformat(), steps.get(d, 0)] for d in days],
                })
                ws += dt.timedelta(days=7)

        best_day = max(race_days, key=lambda d: steps.get(d, 0)) if race_days else None
        hist_start = today - dt.timedelta(days=HISTORY_DAYS - 1)
        walkers.append({
            "id": wid,
            "name": w["name"],
            "color": w["color"],
            "race_steps": race_steps,
            "distance_m": round(dist, 1),
            "pct": round(100 * dist / total, 2),
            "to_go_m": round(total - dist, 1),
            "lat": round(lat, 6), "lon": round(lon, 6), "heading": round(heading),
            "where": where_text(dist, milestones, total),
            "streetview_url": streetview_url(lat, lon, heading),
            "maps_url": maps_url(lat, lon),
            "today_steps": steps.get(today),
            "avg_daily": round(race_steps / len(race_days)) if race_days else 0,
            "best_day": {"date": best_day.isoformat(), "steps": steps.get(best_day, 0)} if best_day else None,
            "milestones": passed,
            "weeks": weeks,
            "history": [[d.isoformat(), steps.get(d)] for d in daterange(hist_start, today)],
        })

    ranked = sorted(walkers, key=lambda x: -x["distance_m"])
    return {
        "title": config["title"],
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "start_date": start.isoformat(),
        "stride_m": stride,
        "total_m": round(total, 1),
        "site_url": config.get("site_url", ""),
        "finish": finish,
        "leader": ranked[0]["id"] if ranked[0]["distance_m"] > ranked[-1]["distance_m"] else None,
        "gap_m": round(ranked[0]["distance_m"] - ranked[-1]["distance_m"], 1),
        "milestones": milestones,
        "walkers": walkers,
    }
