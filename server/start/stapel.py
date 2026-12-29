"""Viele Fotos auf einmal: Sie liegen im Container, bis sie gelesen und abgeholt sind. Gelesen wird eines nach dem anderen im
Hintergrund, auch wenn das iPad aus ist. Wer gerade ein einzelnes Foto einliest, kommt dazwischen dran.
Zugriff nur mit der Nummer des Stapels, die nur das Gerät kennt, das ihn angelegt hat."""
import base64, json, re, shutil, threading, time, traceback
from ablage import DATEN, schreibe
import lesen

ORT = DATEN / "stapel"
WEG = re.compile(r"/stapel/([0-9a-f]{32})/(foto|start|stand|holen|weg)(?:/(\d{1,2}))?")
MAX, ALLE = 60, 300               # Fotos je Stapel und zusammen
BLEIBT, HALB = 30 * 86400, 86400  # gelesene Stapel, nie fertig gesendete
NEU, PAUSE = threading.Event(), threading.Event()
SCHLOSS = threading.Lock()
DAUER = [25.0]                    # Sekunden je Foto, zuletzt gemessen


def hole(p, sonst=None):
    try:
        return json.loads(p.read_text("utf-8"))
    except (OSError, ValueError):
        return sonst


def stapel():
    """Alle gestarteten Stapel, der älteste zuerst."""
    L = [(d["gestartet"], o, d) for o in (ORT.iterdir() if ORT.is_dir() else []) for d in [hole(o / "stand.json")] if d]
    return [(o, d) for _, o, d in sorted(L, key=lambda x: (x[0], x[1].name))]


def offen(o, d):
    return [n for n in range(d["zahl"]) if not (o / f"{n:02}.json").exists()]


def anfrage(pfad, roh):
    m = WEG.fullmatch(pfad)
    if not m:
        raise ValueError("Pfad")
    o, was, nr = ORT / m[1], m[2], int(m[3] or 0)
    if was == "foto":
        if nr >= MAX or (o / "stand.json").exists():
            raise ValueError("Foto")
        lesen.bild(roh)
        with SCHLOSS:
            if sum(1 for _ in ORT.glob("*/*.jpg")) >= ALLE:
                return {"voll": True}
            o.mkdir(parents=True, exist_ok=True)
            schreibe(o / f"{nr:02}.jpg", roh)
        return {"ok": True}
    if was == "weg":
        shutil.rmtree(o, ignore_errors=True)
        return {"ok": True}
    if was == "start" and o.is_dir() and not (o / "stand.json").exists():
        n = json.loads(roh)["zahl"]
        if not isinstance(n, int) or not 0 < n <= MAX or any(not (o / f"{i:02}.jpg").is_file() for i in range(n)):
            raise ValueError("Zahl")
        schreibe(o / "stand.json", json.dumps({"zahl": n, "gestartet": time.time()}).encode())
        NEU.set()
    d = hole(o / "stand.json")
    if not d:
        return {"weg": True}
    if was == "holen":
        e = hole(o / f"{nr:02}.json")
        if e is None:
            raise ValueError("noch nicht gelesen")
        return {**e, "bild": base64.b64encode((o / f"{nr:02}.jpg").read_bytes()).decode()}
    vor = 0
    for p, q in stapel():
        if p == o:
            break
        vor += len(offen(p, q))
    rest = len(offen(o, d))
    return {"zahl": d["zahl"], "fertig": d["zahl"] - rest, "vor": vor, "sek": round((rest + vor) * sum(DAUER) / len(DAUER)) if rest else 0, "pause": bool(rest) and PAUSE.is_set()}


def lies(o, n):
    """Ein Foto lesen, danach die Bilder darauf suchen. Beides genau wie beim einzelnen Einlesen."""
    img, L, t = lesen.bild((o / f"{n:02}.jpg").read_bytes()), [], time.time()
    with lesen.nachrangig():
        lesen.bereit()
        lesen.seite(img, L.append)
    T = []
    for z in L:                                       # nachgelesene Teile ersetzen den ersten Text
        if "text" in z:
            T[z.get("nr", len(T)):z.get("nr", len(T)) + 1] = [z["text"]]
    e = {"zeilen": L, "bilder": None, "fehlt": []}
    with lesen.nachrangig():
        e["fehlt"] = lesen.kontrolle(img, "\n\n".join(T))
    try:
        with lesen.nachrangig():
            e["bilder"] = lesen.suche(img)
    except RuntimeError:
        pass
    if o.is_dir():                                    # inzwischen verworfen?
        schreibe(o / f"{n:02}.json", json.dumps(e, ensure_ascii=False).encode())
    DAUER.append(min(300, time.time() - t))
    del DAUER[:-20]


def raeume_auf():
    for o in ORT.iterdir() if ORT.is_dir() else []:
        try:
            if time.time() - o.stat().st_mtime > (BLEIBT if (o / "stand.json").exists() else HALB):
                shutil.rmtree(o, ignore_errors=True)
        except OSError:
            pass


def arbeite(einmal=False):
    while True:
        try:
            raeume_auf()
            o, n = next(((o, n) for o, d in stapel() for n in offen(o, d)), (None, None))
            if o is None:
                if einmal:
                    return
                NEU.wait(600)
                NEU.clear()
                continue
            # Vor dem Lesen gezählt: Bringt ein Foto den Dienst zum Absturz, ist nach drei Versuchen Schluss
            z = o / f"{n:02}.versuch"
            v = (hole(z) or 0) + 1
            if v > 3:
                schreibe(o / f"{n:02}.json", json.dumps({"zeilen": [], "bilder": None, "fehler": "Dieses Foto ließ sich nicht lesen."}, ensure_ascii=False).encode())
                continue
            schreibe(z, str(v).encode())
            try:
                lies(o, n)
                PAUSE.clear()
            except OSError as e:                      # Mac mini aus: warten, zählt nicht als Versuch
                print("Stapel:", type(e).__name__, e, flush=True)
                if o.is_dir():
                    schreibe(z, str(v - 1).encode())
                PAUSE.set()
                if einmal:
                    return
                NEU.wait(120)
                NEU.clear()
        except Exception:
            traceback.print_exc()
            time.sleep(1 if einmal else 5)


def starten():
    threading.Thread(target=arbeite, daemon=True).start()
