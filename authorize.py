"""One-time setup: link a walker's Google Health account and store the access in GitHub secrets.

  python authorize.py 1     # walker 1 signs in
  python authorize.py 2     # walker 2 signs in (use a private/incognito window if the PC is signed in to walker 1)

Needs client_secret.json (downloaded from Google Cloud Console) in this folder, and the GitHub CLI (gh) signed in.
The refresh token goes straight into GitHub's encrypted secrets and is never printed or saved to disk.
"""
import base64
import datetime as dt
import hashlib
import http.server
import json
import secrets
import shutil
import subprocess
import sys
import urllib.parse
import webbrowser
from pathlib import Path

import requests

from walkrace import health

ROOT = Path(__file__).parent
PORT = 8765
REDIRECT = f"http://localhost:{PORT}/"


def gh_exe():
    found = shutil.which("gh")
    if found:
        return found
    default = Path(r"C:\Program Files\GitHub CLI\gh.exe")
    return str(default) if default.exists() else "gh"


def gh_secret(name, value):
    r = subprocess.run([gh_exe(), "secret", "set", name], input=value, text=True, capture_output=True, cwd=ROOT)
    if r.returncode != 0:
        sys.exit(f"Could not save GitHub secret {name}: {r.stderr.strip()}")


def main():
    if len(sys.argv) != 2 or sys.argv[1] not in ("1", "2"):
        sys.exit("Usage: python authorize.py 1   (or 2)")
    config = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    walker = config["walkers"][int(sys.argv[1]) - 1]

    cs_files = sorted(ROOT.glob("client_secret*.json"))
    if not cs_files:
        sys.exit("Put the OAuth client JSON you downloaded from Google Cloud in this folder (named client_secret....json).")
    client = json.loads(cs_files[0].read_text(encoding="utf-8"))
    client = client.get("web") or client.get("installed")
    cid, csecret = client["client_id"], client["client_secret"]

    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    state = secrets.token_urlsafe(16)
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": cid, "redirect_uri": REDIRECT, "response_type": "code", "scope": health.SCOPE,
        "access_type": "offline", "prompt": "consent select_account", "state": state,
        "code_challenge": challenge, "code_challenge_method": "S256",
    })

    result = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if "code" in q or "error" in q:
                result.update({k: v[0] for k, v in q.items()})
                msg = "Done! You can close this tab and go back to the terminal."
            else:
                msg = "Waiting..."
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<h2 style='font-family:sans-serif'>{msg}</h2>".encode())

        def log_message(self, *a):
            pass

    print(f"\nLinking walker {sys.argv[1]} ({walker['name']}).")
    print("A browser window will open. Sign in with THAT person's Google account (the one used in the Google Health app).")
    print("Google will say the app isn't verified: click 'Advanced' then 'Go to ... (unsafe)'. It's your own app.\n")
    print(f"If no browser opens, paste this link into one:\n{url}\n")
    webbrowser.open(url)
    with http.server.HTTPServer(("localhost", PORT), Handler) as srv:
        while "code" not in result and "error" not in result:
            srv.handle_request()

    if result.get("error"):
        sys.exit(f"Sign-in was cancelled or refused: {result['error']}")
    if result.get("state") != state:
        sys.exit("Security check failed (state mismatch). Please run again.")

    r = requests.post("https://oauth2.googleapis.com/token", data={
        "code": result["code"], "client_id": cid, "client_secret": csecret, "redirect_uri": REDIRECT,
        "grant_type": "authorization_code", "code_verifier": verifier,
    }, timeout=30)
    if r.status_code != 200:
        sys.exit(f"Google refused the sign-in code: {r.json().get('error_description', r.text[:200])}")
    tok = r.json()
    if "refresh_token" not in tok:
        sys.exit("Google did not return a long-lived token. Remove the app at myaccount.google.com/permissions and try again.")
    if health.SCOPE not in tok.get("scope", ""):
        sys.exit("Step access wasn't granted. Run again and tick the box for activity and fitness data.")

    ident = requests.get("https://health.googleapis.com/v4/users/me/identity",
                         headers={"Authorization": f"Bearer {tok['access_token']}"}, timeout=30)
    if ident.status_code != 200:
        sys.exit(f"Signed in, but the Google Health API said: {ident.text[:300]}\n"
                 "(ACCOUNT_NOT_LINKED means this Google account isn't set up in the Google Health app yet.)")

    today = dt.date.today()
    recent = health.daily_steps(tok["access_token"], today - dt.timedelta(days=6), today)
    print("It works! Steps for the last 7 days:")
    for d in sorted(recent):
        print(f"  {d:%a %d %b}: {recent[d]:,}")

    gh_secret("GOOGLE_CLIENT_ID", cid)
    gh_secret("GOOGLE_CLIENT_SECRET", csecret)
    gh_secret(walker["token_secret"], tok["refresh_token"])
    print(f"\nSaved to GitHub secrets ({walker['token_secret']}). Walker {sys.argv[1]} is linked.")


if __name__ == "__main__":
    main()
