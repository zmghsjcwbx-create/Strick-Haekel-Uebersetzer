"""Hält die Webseite am Laufen und nimmt neue Versionen an.

Bleibt fest im Container. Alles andere (Webseite und dienst.py) kommt als Paket.
Ein Paket wird erst geprüft, dann auf Probe gestartet, dann umgeschaltet. Klappt
etwas nicht, läuft die vorige Version weiter. Ganz zur Not die eingebaute.
"""
import hashlib, hmac, io, json, os, re, shutil, signal, subprocess, sys, threading, time, urllib.request, zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

E = os.environ.get
DATEN = Path(E("DATEN", "/data"))
EINGEBAUT = Path(E("EINGEBAUT", "/app/start"))
SCHLUESSEL = Path(E("SCHLUESSEL", "/data/schluessel"))
PORT, PROBE, ANNAHME = int(E("PORT", 8081)), int(E("PROBE", 8082)), int(E("ANNAHME", 8090))
WARTEN = float(E("WARTEN", 30))          # so lange darf eine Version zum Starten brauchen
RUHE = float(E("RUHE", 60))              # drei Abstürze in dieser Zeit: zurück zur vorigen Version
BEHALTEN = 5
MAX_PAKET, MAX_INHALT = 50 << 20, 200 << 20
NAME = re.compile(r"\d+(?:\.\d+)*-\d{8}-\d{6}")
VERS = DATEN / "versionen"
STAND = DATEN / "stand.json"
START = "eingebaut"


def sag(*t):
    print(time.strftime("%d.%m. %H:%M:%S"), *t, flush=True)


class Fehler(Exception):
    pass


class Verwalter:
    def __init__(self):
        VERS.mkdir(parents=True, exist_ok=True)
        for p in VERS.glob("*.neu"):
            shutil.rmtree(p, ignore_errors=True)
        self.lock = threading.RLock()
        self.ende = False
        self.proc = None
        self.abst = []
        try:
            s = json.loads(STAND.read_text())
        except (OSError, ValueError):
            s = {}
        self.aktuell, self.vorige = s.get("aktuell", START), s.get("vorige", START)

    def ordner(self, n):
        return EINGEBAUT if n == START else VERS / n

    def da(self, n):
        return n == START or bool(NAME.fullmatch(n or "")) and (self.ordner(n) / "dienst.py").is_file()

    def merke(self, aktuell, vorige):
        self.aktuell, self.vorige = aktuell, vorige
        t = STAND.with_suffix(".tmp")
        with open(t, "w") as f:
            json.dump({"aktuell": aktuell, "vorige": vorige}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(t, STAND)

    def starte(self, n, port):
        o = self.ordner(n)
        return subprocess.Popen([sys.executable, "-u", "-B", str(o / "dienst.py")], cwd=o, start_new_session=True,
                                env={**os.environ, "PORT": str(port), "VERSION_NAME": n, "PYTHONDONTWRITEBYTECODE": "1"})

    @staticmethod
    def stoppe(p):
        if p and p.poll() is None:
            for s, w in ((signal.SIGTERM, 5), (signal.SIGKILL, 5)):
                try:
                    os.killpg(p.pid, s)
                    p.wait(w)
                    return
                except ProcessLookupError:
                    return
                except subprocess.TimeoutExpired:
                    pass

    @staticmethod
    def gesund(n, port):
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(f"http://127.0.0.1:{port}/gesund", timeout=5) as r:
                return json.load(r).get("version") == n
        except (OSError, ValueError, AttributeError):
            return False

    def warte(self, p, n, port):
        bis = time.monotonic() + WARTEN
        while time.monotonic() < bis and p.poll() is None:
            if self.gesund(n, port):
                return True
            time.sleep(.2)
        return False

    def laufen(self, n):
        """Startet n auf dem richtigen Platz. True, wenn sie antwortet."""
        self.stoppe(self.proc)
        self.proc = self.starte(n, PORT)
        self.abst = []
        return self.warte(self.proc, n, PORT)

    def schalte(self, n):
        """Auf n umschalten, bei Fehlern bleibt es bei der bisherigen."""
        with self.lock:
            if not self.da(n):
                raise Fehler(f"Version {n} gibt es hier nicht.")
            p = self.starte(n, PROBE)
            try:
                if not self.warte(p, n, PROBE):
                    raise Fehler(f"{n} startet nicht richtig. Es läuft weiter {self.aktuell}.")
            finally:
                self.stoppe(p)
            alt, davor = self.aktuell, self.vorige
            if self.laufen(n):
                if n != alt:
                    self.merke(n, alt)
                sag("Umgeschaltet auf", n)
                return
            sag(n, "antwortet nicht, zurück zu", alt)
            if not self.laufen(alt):
                self.notfall(davor)
            raise Fehler(f"{n} lief nur auf Probe. Es läuft wieder {self.aktuell}.")

    def notfall(self, zuerst=None):
        for n in dict.fromkeys([zuerst or self.vorige, START]):
            if self.da(n) and self.laufen(n):
                self.merke(n, START)
                sag("Zurückgegangen auf", n)
                return
        sag("Keine Version startet. Neuer Versuch folgt.")

    def nimm(self, n, paket):
        if not NAME.fullmatch(n):
            raise Fehler("Der Name der Version passt nicht.")
        with self.lock:
            ziel, neu = VERS / n, VERS / (n + ".neu")
            if ziel.exists():
                raise Fehler("Diese Version ist schon da.")
            try:
                with zipfile.ZipFile(io.BytesIO(paket)) as z:
                    if sum(i.file_size for i in z.infolist()) > MAX_INHALT:
                        raise Fehler("Das Paket ist zu groß.")
                    for i in z.infolist():
                        t = i.filename.split("/")
                        if i.is_dir() or i.filename.startswith("/") or "\\" in i.filename or any(x in ("", ".", "..") for x in t):
                            raise Fehler("Im Paket ist ein unerlaubter Dateiname.")
                        f = neu.joinpath(*t)
                        f.parent.mkdir(parents=True, exist_ok=True)
                        f.write_bytes(z.read(i))
                for m in ("dienst.py", "webseite/index.html", "webseite/sw.js"):
                    if not (neu / m).is_file():
                        raise Fehler(f"Im Paket fehlt {m}.")
                os.rename(neu, ziel)
            except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as e:
                raise Fehler(f"Das Paket ist nicht lesbar: {e}")
            finally:
                shutil.rmtree(neu, ignore_errors=True)
            try:
                self.schalte(n)
            except Fehler:
                shutil.rmtree(ziel, ignore_errors=True)
                raise
            self.raeume()

    def liste(self):
        return sorted((p.name for p in VERS.iterdir() if NAME.fullmatch(p.name)), key=lambda n: n.split("-", 1)[1], reverse=True)

    def raeume(self):
        for n in self.liste()[BEHALTEN:]:
            if n not in (self.aktuell, self.vorige):
                shutil.rmtree(self.ordner(n), ignore_errors=True)

    def info(self):
        return {"aktuell": self.aktuell, "vorige": self.vorige, "vorhanden": self.liste() + [START],
                "gesund": self.gesund(self.aktuell, PORT)}

    def wache(self):
        with self.lock:
            if not (self.da(self.aktuell) and self.laufen(self.aktuell)):
                sag(self.aktuell, "startet nicht")
                self.notfall()
        stumm = runde = 0
        while not self.ende:
            time.sleep(1)
            runde += 1
            with self.lock:
                if self.ende:
                    break
                if self.proc.poll() is None:
                    if runde % 30 == 0:
                        stumm = 0 if self.gesund(self.aktuell, PORT) else stumm + 1
                        if stumm >= 3:
                            sag("Keine Antwort mehr, Neustart")
                            self.stoppe(self.proc)
                            stumm = 0
                    continue
                t = time.monotonic()
                ab = [x for x in self.abst if t - x < RUHE] + [t]
                sag(self.aktuell, "ist abgebrochen,", len(ab), "mal")
                if len(ab) >= 3:
                    self.notfall()
                else:
                    self.proc = self.starte(self.aktuell, PORT)
                    self.abst = ab


class Annahme(BaseHTTPRequestHandler):
    v = None
    benutzt = {}
    sperre = threading.Lock()
    timeout = 60

    def log_message(self, *a):
        pass

    def antwort(self, code, d):
        b = json.dumps(d, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(b)
        self.close_connection = True

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            n = -1
        if not 0 <= n <= MAX_PAKET:
            return self.antwort(413, {"fehler": "Größe passt nicht."})
        name, zeit = self.headers.get("X-Name", ""), self.headers.get("X-Zeit", "")
        summe, sig = self.headers.get("X-Summe", ""), self.headers.get("X-Signatur", "")
        soll = hmac.new(SCHLUESSEL.read_bytes().strip(), "\n".join([self.path, name, zeit, summe]).encode(), "sha256").hexdigest()
        jetzt = time.time()
        if not hmac.compare_digest(soll.encode(), sig.encode()) or not zeit.isdigit() or abs(jetzt - int(zeit)) > 300:
            sag("Abgelehnt: Schlüssel oder Uhrzeit passt nicht")
            while n > 0 and (x := self.rfile.read(min(n, 1 << 16))):      # verwerfen, sonst kommt die Absage nicht an
                n -= len(x)
            return self.antwort(403, {"fehler": "Schlüssel oder Uhrzeit passt nicht."})
        # Erst nach der Prüfung des Schlüssels wird der Inhalt verwendet
        b = self.rfile.read(n)
        if hashlib.sha256(b).hexdigest() != summe:
            return self.antwort(400, {"fehler": "Das Paket kam beschädigt an."})
        with self.sperre:
            for k in [k for k, t in self.benutzt.items() if jetzt - t > 700]:
                del self.benutzt[k]
            if sig in self.benutzt:
                return self.antwort(403, {"fehler": "Diese Anfrage gab es schon."})
            self.benutzt[sig] = jetzt
        try:
            if self.path == "/neu":
                self.v.nimm(name, b)
            elif self.path == "/zurueck":
                self.v.schalte(name or self.v.vorige)
            elif self.path != "/stand":
                return self.antwort(404, {"fehler": "Unbekannt."})
            self.antwort(200, self.v.info())
        except Fehler as e:
            sag("Nicht übernommen:", e)
            self.antwort(409, {"fehler": str(e), **self.v.info()})


def tailscale(v):
    """Eigenes Tailscale im Container, ohne besondere Rechte. HTTPS macht `tailscale serve`."""
    sock, name = "/tmp/tailscaled.sock", E("TS_NAME", "strick")
    ts = ["tailscale", f"--socket={sock}"]

    def dienst():
        while not v.ende:
            v.ts = subprocess.Popen(["tailscaled", "--tun=userspace-networking", f"--statedir={DATEN}/tailscale", f"--socket={sock}",
                                     "--outbound-http-proxy-listen=127.0.0.1:1055"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            v.ts.wait()
            if not v.ende:
                sag("Tailscale ist beendet, Neustart")
                time.sleep(3)
    threading.Thread(target=dienst, daemon=True).start()
    while not v.ende:
        time.sleep(2)
        if all(subprocess.run(ts + b).returncode == 0 for b in (
                ["up", f"--hostname={name}", "--accept-dns=false"],
                ["serve", "--bg", "--https=443", f"http://127.0.0.1:{PORT}"],
                ["serve", "--bg", "--https=8443", f"http://127.0.0.1:{ANNAHME}"])):
            break
        sag("Tailscale ist noch nicht bereit")
        time.sleep(5)
    if not v.ende:
        d = json.loads(subprocess.run(ts + ["status", "--json"], capture_output=True).stdout or "{}")
        sag("Erreichbar: https://" + d.get("Self", {}).get("DNSName", name).rstrip("."))


def main():
    if len(SCHLUESSEL.read_bytes().strip()) < 32:
        sys.exit("Der Schlüssel fehlt oder ist zu kurz.")
    v = Annahme.v = Verwalter()
    v.ts = None
    srv = ThreadingHTTPServer(("127.0.0.1", ANNAHME), Annahme)
    srv.daemon_threads = True

    def schluss(*_):
        v.ende = True
        threading.Thread(target=srv.shutdown, daemon=True).start()
    signal.signal(signal.SIGTERM, schluss)
    signal.signal(signal.SIGINT, schluss)
    threading.Thread(target=v.wache, daemon=True).start()
    if E("OHNE_TAILSCALE") != "1":
        threading.Thread(target=tailscale, args=(v,), daemon=True).start()
    srv.serve_forever()
    v.stoppe(v.proc)
    if v.ts and v.ts.poll() is None:
        v.ts.terminate()


if __name__ == "__main__":
    main()
