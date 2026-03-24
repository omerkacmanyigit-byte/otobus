#!/usr/bin/env python3
"""
Basit proxy sunucu:
  - Statik dosyaları servis eder (index.html vb.)
  - /api/buses  → IETT API'sine server-side istek atar, CORS yok
"""
import http.server
import urllib.request
import urllib.error
import json
import os
import ssl
import re
from html.parser import HTMLParser

PORT = int(os.environ.get("PORT", 3000))
IETT_BASE = "https://iett.istanbul/tr/RouteStation/GetStationInfo?langid=1&dcode="

HEADERS = {
    "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
                  "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1",
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "Accept-Language": "tr-TR,tr;q=0.9",
    "Referer": "https://iett.istanbul/",
    "X-Requested-With": "XMLHttpRequest",
}


class BusHTMLParser(HTMLParser):
    """
    Parses IETT HTML like:
      <div class="line-item">
        <div class="content">
          <span>62</span>
          <p>KAĞITHANE - KABATAŞ <b>(17:28) 1 dk</b></p>
        </div>
      </div>
    """
    def __init__(self):
        super().__init__()
        self.buses = []
        self._in_content = False
        self._in_span    = False
        self._in_p       = False
        self._in_b       = False
        self._cur = {}

    def handle_starttag(self, tag, attrs):
        cls = dict(attrs).get('class', '')
        if tag == 'div' and 'content' in cls and 'content-header' not in cls:
            self._in_content = True
            self._cur = {}
        if self._in_content:
            if tag == 'span': self._in_span = True
            if tag == 'p':    self._in_p    = True
            if tag == 'b':    self._in_b    = True

    def handle_endtag(self, tag):
        if tag == 'span': self._in_span = False
        if tag == 'b':    self._in_b    = False
        if tag == 'p':    self._in_p    = False
        if tag == 'div' and self._in_content:
            if self._cur.get('line'):
                self.buses.append(self._cur)
            self._in_content = False

    def handle_data(self, data):
        data = data.strip()
        if not data:
            return
        if self._in_span and self._in_content:
            self._cur['line'] = data
        elif self._in_b and self._in_content:
            # "(17:28) 1 dk"
            m = re.search(r'\((\d{2}:\d{2})\)\s*(\d+)\s*dk', data)
            if m:
                self._cur['saat']   = m.group(1)
                self._cur['dakika'] = int(m.group(2))
        elif self._in_p and not self._in_b and self._in_content:
            self._cur.setdefault('guzergah', '')
            self._cur['guzergah'] += data


def parse_iett_html(html: str) -> list:
    parser = BusHTMLParser()
    parser.feed(html)
    return parser.buses


class ProxyHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.startswith("/api/buses"):
            # ?dcode=116481 parametresini al, yoksa varsayılan kullan
            dcode = "116481"
            if "?" in self.path:
                qs = self.path.split("?", 1)[1]
                for part in qs.split("&"):
                    if part.startswith("dcode="):
                        dcode = part.split("=", 1)[1]
            self._proxy_buses(dcode)
        elif self.path == "/ping":
            self._send(200, "application/json", b'{"status":"ok"}')
        else:
            super().do_GET()

    def _proxy_buses(self, dcode="116481"):
        try:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(IETT_BASE + dcode, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
                raw = resp.read()
            html   = raw.decode('utf-8', errors='replace')
            buses  = parse_iett_html(html)
            result = json.dumps({"buses": buses}, ensure_ascii=False).encode('utf-8')
            print(f"[BUS] OK - {len(buses)} otobus bulundu")
            self._send(200, "application/json", result)
        except urllib.error.HTTPError as e:
            body = e.read()
            print(f"[BUS] HTTPError {e.code}: {body[:200]}")
            self._send(e.code, "application/json",
                       json.dumps({"error": f"HTTP {e.code}", "detail": body.decode(errors='replace')[:300]}).encode())
        except Exception as e:
            print(f"[BUS] Exception: {type(e).__name__}: {e}")
            self._send(502, "application/json",
                       json.dumps({"error": type(e).__name__, "detail": str(e)}).encode())

    def _send(self, code, ctype, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):
        path = args[0] if args else ""
        if "/api/buses" in str(path):
            print(f"[BUS] {args}")
        else:
            super().log_message(fmt, *args)


if __name__ == "__main__":
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    print(f"[OK]  Sunucu baslatildi -> http://localhost:{PORT}")
    print(f"[*]   Telefon icin    -> http://<bilgisayar-ip>:{PORT}")
    print(f"[BUS] Proxy endpoint  -> http://localhost:{PORT}/api/buses")
    print("      (Durdurmak icin Ctrl+C)\n")
    with http.server.HTTPServer(("", PORT), ProxyHandler) as srv:
        srv.serve_forever()
