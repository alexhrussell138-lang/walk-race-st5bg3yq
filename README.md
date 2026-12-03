# Adelaide â†’ Melbourne walk race

Two walkers race along the 725 km road route (South Eastern Fwy â†’ Dukes Hwy â†’ Western Hwy)
using their real daily steps from the Google Health app (Fitbit Air).

- **Every 3 hours** GitHub Actions fetches both walkers' steps, rebuilds the interactive map and publishes it to GitHub Pages.
- **Every Monday ~7am Adelaide time** it emails a weekly report (standings, Street View links, towns passed, daily best highlights, year-long step graphs).
- Distance = steps Ã— 0.762 m (average stride). The race ends when the first person reaches Melbourne; the final email announces the winner.

## Files

| File | What it does |
|---|---|
| `config.json` | Names, colours, start date, stride length |
| `data/route.json` | Route geometry (OpenStreetMap / OSRM) |
| `data/towns.json` | Towns used as milestones |
| `build.py` | Fetches steps, builds the site in `site/`, sends the email |
| `authorize.py` | One-time: links a walker's Google account and saves access in GitHub secrets |
| `web/index.html` | The interactive map page |
| `walkrace/` | Route maths, Google Health API, race logic, email |
| `.github/workflows/walk.yml` | The schedule |

## Secrets (GitHub â†’ Settings â†’ Secrets and variables â†’ Actions)

`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `WALKER1_REFRESH_TOKEN`, `WALKER2_REFRESH_TOKEN`
(set by `authorize.py`), `GMAIL_ADDRESS`, `GMAIL_APP_PASSWORD`, `EMAIL_TO` (comma-separated).
Nothing sensitive is stored in the code. The published page shows only first names and step counts.

## Handy commands

```
python build.py --sample --today 2027-01-18 --email-preview   # preview with made-up data
gh workflow run walk.yml -f send_email=true                    # send last week's email now
gh workflow run walk.yml -f force_email=true                   # re-send it
```

If an email ever stops arriving, check the Actions tab. An `invalid_grant` error means that walker
needs to run `python authorize.py 1` (or `2`) again.
