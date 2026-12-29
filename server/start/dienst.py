"""Liefert die Webseite aus. Kommt mit jedem Paket mit und lässt sich deshalb aus der Ferne ändern."""
import gzip, hashlib, importlib, json, os, traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ORT = Path(__file__).resolve().parent / "webseite"
ART = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".json": "application/json; charset=utf-8",
       ".webmanifest": "application/manifest+json; charset=utf-8", ".png": "image/png",
       ".woff2": "font/woff2", ".gz": "application/octet-stream"}
MAX_BYTES = 12 << 20


def lade(name):
    """Lesen, Ablage und Reiter sind Zugaben: Klappt eine nicht, läuft die Webseite trotzdem."""
    try:
        return importlib.import_module(name)
    except Exception:
        traceback.print_exc()


lesen, ablage, pruefen, stapel = map(lade, ("lesen", "ablage", "pruefen", "stapel"))
seite = (ORT / "index.html").read_text("utf-8")
try:
    seite = pruefen.einbauen(seite)
except Exception:
    traceback.print_exc()
    pruefen = None
# Nur was beim Start da ist, wird ausgeliefert
D = {}
for f in (*ORT.iterdir(), *(ORT / "bausteine").glob("*")):
    if f.is_file() and f.suffix in ART:
        b = seite.encode() if f == ORT / "index.html" else f.read_bytes()
        D["/" + f.relative_to(ORT).as_posix()] = (ART[f.suffix], b, None if f.suffix in (".png", ".woff2", ".gz") else gzip.compress(b, 6),
                                                  '"' + hashlib.sha256(b).hexdigest()[:20] + '"')
D["/"] = D["/index.html"]


class Seite(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *a):
        pass

    def raus(self, code, art, b, *kopf):
        self.send_response(code)
        for k, w in (("Content-Type", art), ("Content-Length", str(len(b))), ("Cache-Control", "no-cache"),
                     ("X-Content-Type-Options", "nosniff"), ("X-Frame-Options", "DENY"), ("Referrer-Policy", "no-referrer"), *kopf):
            self.send_header(k, w)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(b)

    def do_GET(self):
        p = self.path.split("?", 1)[0]
        if p == "/gesund":
            return self.raus(200, ART[".json"], json.dumps({"version": os.environ.get("VERSION_NAME"), "lesen": bool(lesen), "ablage": bool(ablage), "pruefen": bool(pruefen), "stapel": bool(stapel)}).encode())
        if p not in D:
            return self.raus(404, "text/plain; charset=utf-8", "Nicht gefunden".encode())
        art, b, gz, tag = D[p]
        if self.headers.get("If-None-Match", "").removeprefix("W/") == tag:
            self.send_response(304)
            self.send_header("ETag", tag)
            self.end_headers()
            return
        if gz and "gzip" in self.headers.get("Accept-Encoding", ""):
            return self.raus(200, art, gz, ("ETag", tag), ("Content-Encoding", "gzip"), ("Vary", "Accept-Encoding"))
        self.raus(200, art, b, ("ETag", tag), ("Vary", "Accept-Encoding"))

    do_HEAD = do_GET

    def do_POST(self):
        def js(code, d):
            self.close_connection = True
            self.raus(code, ART[".json"], json.dumps(d, ensure_ascii=False).encode(), ("Connection", "close"))
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        # Die eigene Kopfzeile verhindert, dass fremde Webseiten hier etwas auslösen
        if self.headers.get("X-Pruefen") != "1" or not 0 < n <= MAX_BYTES:
            return js(403, {"fehler": "Das Bild ist zu groß oder die Anfrage ist nicht erlaubt."})
        try:
            roh = self.rfile.read(n)
            if self.path == "/lesen":
                return lesen.lies(self, roh)
            if self.path == "/bilder":
                return lesen.bilder(self, roh)
            if self.path == "/kontrolle":
                return lesen.pruefe(self, roh)
            if self.path.startswith("/stapel/"):
                return js(200, stapel.anfrage(self.path, roh))
            if self.path == "/speichern":
                return js(200, ablage.speichere(json.loads(roh)))
            if self.path == "/melden":
                return js(200, ablage.melde(json.loads(roh)))
            if self.path in ("/abholen", "/meldungen"):
                z = ablage.abholen(self.path, self.headers, roh)
                return js(403, {"fehler": "Schlüssel oder Uhrzeit passt nicht."}) if z is None else self.raus(200, "application/zip", z)
            if self.path == "/netz":
                d = ablage.netz(self.headers, roh)
                return js(403, {"fehler": "Schlüssel oder Uhrzeit passt nicht."}) if d is None else js(200, d)
            js(404, {"fehler": "Gibt es nicht."})
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except (OSError, AttributeError) as e:       # Platte voll oder Zugabe fehlt: später noch einmal versuchen
            print(self.path, type(e).__name__, e, flush=True)
            js(503, {"fehler": "Das geht gerade nicht."})
        except Exception as e:
            print(self.path, type(e).__name__, e, flush=True)
            js(400, {"fehler": "Das hat nicht geklappt."})


if __name__ == "__main__":
    if stapel:
        stapel.starten()
    ThreadingHTTPServer(("127.0.0.1", int(os.environ["PORT"])), Seite).serve_forever()
