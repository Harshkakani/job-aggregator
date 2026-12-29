"""One-time Gmail consent (read-only). Run locally: python -m tools.gmail_auth"""
import json
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


def main():
    client = json.loads(Path("client_secret.json").read_text(encoding="utf-8"))["installed"]
    state, got = secrets.token_urlsafe(16), {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
            if query.get("state") == state:
                got.update(query)
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            self.wfile.write(b"Done. You can close this tab.")

        def log_message(self, *args):
            pass  # the request line contains the one-time code
    server = HTTPServer(("127.0.0.1", 0), Handler)
    redirect = f"http://127.0.0.1:{server.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(dict(
        client_id=client["client_id"], redirect_uri=redirect, response_type="code", scope=SCOPE, access_type="offline", prompt="consent", state=state))
    print("Opening your browser. If nothing opens, visit:\n" + url)
    webbrowser.open(url)
    while "code" not in got and "error" not in got:
        server.handle_request()
    if "error" in got:
        raise SystemExit(f"Google returned: {got['error']}")
    data = httpx.post("https://oauth2.googleapis.com/token", data=dict(
        client_id=client["client_id"], client_secret=client["client_secret"], code=got["code"], grant_type="authorization_code", redirect_uri=redirect)).raise_for_status().json()
    Path("gmail_oauth.json").write_text(json.dumps(dict(client_id=client["client_id"], client_secret=client["client_secret"], refresh_token=data["refresh_token"])), encoding="utf-8")
    print("Saved gmail_oauth.json. Continue with step 6 in the README.")


if __name__ == "__main__":
    main()
