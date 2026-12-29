"""Liest Fotos über Ollama auf dem Mac mini. „Foto einlesen“ und der Reiter „Prüfen“ nutzen beide genau das hier.
Das Foto wird nicht gespeichert. Viele Fotos auf einmal: stapel.py."""
import base64, contextlib, io, json, os, re, threading, time, urllib.error, urllib.request
from pathlib import Path
import numpy as np
from PIL import Image
from bloecke import mit_zeilen, textanteil
from luecken import bekannt, ergaenzen, gedruckt, haelften, luecken, uebersehen

HIER = Path(__file__).resolve().parent
OLLAMA = os.environ.get("OLLAMA", "http://ollama:11434").rstrip("/")
MODELL = os.environ.get("MODELL", "qwen3.6:35b")
PROXY = os.environ.get("LESE_PROXY")
NETZ = urllib.request.build_opener(urllib.request.ProxyHandler({"http": PROXY} if PROXY else {}))
MAX_PIXEL = 2400 * 2400
Image.MAX_IMAGE_PIXELS = MAX_PIXEL
EINER = threading.Lock()          # ein Foto nach dem anderen, sonst wird der Speicher knapp
WARTEN = []                       # wer gerade vor dem Gerät wartet, kommt vor der Warteschlange dran


@contextlib.contextmanager
def dran(vorher=None):
    WARTEN.append(1)
    try:
        if not EINER.acquire(blocking=False):
            if vorher:
                vorher()
            EINER.acquire()
    finally:
        WARTEN.pop()
    try:
        yield
    finally:
        EINER.release()


@contextlib.contextmanager
def nachrangig():
    while True:
        if not WARTEN and EINER.acquire(timeout=1):
            break
        time.sleep(.2)
    try:
        yield
    finally:
        EINER.release()
AUFTRAG = "".join(json.loads(z) for z in re.findall(r'"(?:[^"\\]|\\.)*"', re.search(
    r"AUFTRAG = \((.*?)\)\n", (HIER / "engines.py").read_text("utf-8"), re.S)[1]))


def bereit():
    """Kurz nachfragen, damit das iPad bei ausgeschaltetem Mac mini nicht lange wartet."""
    try:
        with NETZ.open(OLLAMA + "/api/version", timeout=8) as r:
            r.read()
    except urllib.error.HTTPError as e:
        raise OSError(f"Mac mini nicht erreichbar ({e.code})")


def lesen(bild, auftrag=AUFTRAG, laenge=6000):
    p = io.BytesIO()
    bild.save(p, "PNG")
    d = {"model": MODELL, "stream": False, "think": False, "keep_alive": "30m",
         "options": {"temperature": 0, "num_ctx": 16384, "num_predict": laenge},
         "messages": [{"role": "user", "content": auftrag, "images": [base64.b64encode(p.getvalue()).decode()]}]}
    try:
        with NETZ.open(urllib.request.Request(OLLAMA + "/api/chat", json.dumps(d).encode(), {"Content-Type": "application/json"}), timeout=300) as r:
            e = json.load(r)
    except urllib.error.HTTPError as x:
        if x.code in (502, 503, 504):      # kommt vom Tailscale-Durchgang: Mac mini nicht erreichbar
            raise OSError("Mac mini nicht erreichbar")
        raise RuntimeError("Das Modell konnte ihn nicht lesen.")
    if e.get("done_reason") == "length":
        raise RuntimeError("Das Modell hat sich an einer Stelle verhakt.")
    return e["message"]["content"].strip()


def bild(roh):
    try:
        img = Image.open(io.BytesIO(roh))
    except OSError:
        raise ValueError("Bild")
    if img.format != "JPEG" or img.width * img.height > MAX_PIXEL:
        raise ValueError("Bild")
    return img.convert("RGB")


def antwort(h):
    """Antwort in einzelnen Zeilen, jede geht sofort hinaus."""
    h.send_response(200)
    for k, w in (("Content-Type", "application/x-ndjson; charset=utf-8"), ("Cache-Control", "no-store"), ("Connection", "close")):
        h.send_header(k, w)
    h.end_headers()
    h.close_connection = True

    def sende(d):
        h.wfile.write(json.dumps(d, ensure_ascii=False).encode() + b"\n")
        h.wfile.flush()
    return sende


def seite(img, sende):
    """Eine Seite lesen. Fehlt danach Text, wird der Teil in zwei Hälften noch einmal gelesen und ergänzt."""
    t = time.time()
    T = mit_zeilen(img) or [(img, [])]
    texte = []
    sende({"teile": len(T)})
    for x, _ in T:
        try:
            texte.append(lesen(x))
            sende({"text": texte[-1]})
        except RuntimeError as e:
            texte.append(e)
            sende({"text": ""})
    for i, ((x, zeilen), alt) in enumerate(zip(T, texte)):
        kaputt = isinstance(alt, RuntimeError)
        try:
            zeilen = gedruckt(x, zeilen)
            if not zeilen or not kaputt and not luecken(zeilen, alt):
                if kaputt:
                    sende({"hinweis": str(alt)})
                continue
            sende({"nachlesen": True})
            N = [lesen(y) for y in haelften(x, zeilen)]
            if not kaputt:
                fremd = [n for n in N if len(n.split()) > 7 and not bekannt(alt, n)]
                N = [n for n in N if n not in fremd]
                if fremd:
                    sende({"hinweis": "Vielleicht fehlt ein Absatz. Bitte vergleiche den Text mit dem Bild."})
            neu = "\n\n".join(N)
            text, dazu = (neu, []) if kaputt else ergaenzen(alt, neu)
            if kaputt or dazu:
                sende({"nr": i, "text": text, "ergaenzt": dazu})
        except RuntimeError as e:
            if kaputt:
                sende({"hinweis": str(e)})
    sende({"fertig": round(time.time() - t, 1)})


def lies(h, roh):
    """Foto (JPEG) herein, je gelesenem Teil eine Zeile hinaus: So ist der Anfang sofort zu sehen."""
    img = bild(roh)
    sende = antwort(h)
    try:
        with dran(lambda: sende({"wartet": True})):
            bereit()
            seite(img, sende)
    except (BrokenPipeError, ConnectionResetError):
        pass
    except OSError as e:
        print("Lesen:", type(e).__name__, e, flush=True)
        sende({"fehler": "Der Mac mini mit dem Leseprogramm antwortet nicht."})
    except Exception as e:
        print("Lesen:", type(e).__name__, e, flush=True)
        sende({"fehler": "Das Lesen hat nicht geklappt."})


ARTEN = ("fertig", "detail", "schritt", "strickschrift", "schnitt", "legende")
BILDER = """Diese Seite stammt aus einer Strick- oder Häkelanleitung. Finde jedes Bild darauf: Fotos, Strickschriften und Häkelschriften (Raster oder Zeichnung aus Maschenzeichen), Schnittzeichnungen (Umriss eines Teils mit Maßen), Schrittbilder und Zeichenerklärungen zu Strickschriften. Lass weg: Logos, Zierbilder, Symbole, Texttabellen, geschriebene Reihen („Row 1 …“), Bedienknöpfe.
Gib für jedes Bild ein Objekt:
"box": [x1,y1,x2,y2] in Tausendsteln der Seitenbreite und Seitenhöhe. Alle Zahlen, Pfeile und Überschriften, die am Bild stehen, gehören hinein. Eine Zeichenerklärung in mehreren Spalten ist ein einziges Bild.
"art": eins von "fertig" (Foto des fertigen Stücks), "detail" (Nahaufnahme), "schritt" (Arbeitsschritt), "strickschrift", "schnitt", "legende" (Zeichenerklärung)
"name": die gedruckte Überschrift oder Nummer des Bildes oder der gedruckte Name des gezeichneten Teils, wörtlich, sonst ""
"bildtext": ein gedruckter Satz, der das Bild erklärt, wörtlich, sonst ""
"deutsch": der Bildtext auf Deutsch, sonst ""
"stelle": die ersten sechs Wörter des Absatzes der Anleitung, für den man das Bild braucht, wörtlich in der Sprache der Seite, sonst "". Bei "schritt" ist das der Absatz direkt über dem Bild.
"woerter": nur bei "legende": die gedruckten Bedeutungen der Zeichen, wörtlich, als Liste, sonst []
Antworte nur mit einer JSON-Liste."""
SATZ = ("Dieses Bild steht in einer Strick- oder Häkelanleitung{}. Schreibe einen kurzen deutschen Satz, was darauf zu sehen ist, damit man es "
        "beim Arbeiten wiedererkennt. Benutze übliche Wörter wie Masche, Nadel, Nadelspiel, Häkelnadel, Reihe, Runde. "
        "Nur was sicher zu sehen ist, keine Vermutung, keine Zahlen, kein Lob, nichts über Personen, Schrift oder Logos. Schreibe nicht, ob es gestrickt oder gehäkelt ist und womit es gearbeitet wurde. Antworte nur mit dem Satz.")


def liste(text):
    """Antwort des Modells prüfen. Was nicht passt, fällt weg."""
    m = re.search(r"\[.*\]", text, re.S)
    try:
        roh = json.loads(m[0]) if m else []
    except ValueError:
        return []
    aus = []
    for o in roh if isinstance(roh, list) else []:
        b = o.get("box") if isinstance(o, dict) else None
        if not (isinstance(b, list) and len(b) == 4 and all(isinstance(v, (int, float)) for v in b)) or o.get("art") not in ARTEN:
            continue
        x1, y1, x2, y2 = (min(1000, max(0, v)) for v in b)
        if x2 - x1 < 30 or y2 - y1 < 15:
            continue
        if o["art"] == "detail" and (x2 - x1) * (y2 - y1) < 8000 and not o.get("bildtext"):
            continue                                          # winzig: meist ein Logo
        w = o.get("woerter")
        aus.append({"box": [x1, y1, x2, y2], "art": o["art"], **{k: str(o.get(k) or "")[:300] for k in ("name", "bildtext", "deutsch", "stelle")},
                    "woerter": [str(v)[:80] for v in w[:30]] if isinstance(w, list) else [], "text": ""})
    return aus[:12]


def nur_text(img, box):
    """Das Modell hält auf Seiten ohne Bild manchmal einen Absatz oder die ganze Seite für eine Strickschrift."""
    x1, y1, x2, y2 = box
    if x2 - x1 > 950 and y2 - y1 > 950:
        return True
    a = np.asarray(img)[int(y1 * img.height / 1000):int(y2 * img.height / 1000), int(x1 * img.width / 1000):int(x2 * img.width / 1000)]
    return min(a.shape[:2]) > 20 and textanteil(Image.fromarray(a)) > .3


def suche(img):
    aus = [o for o in liste(lesen(img, BILDER, 3500)) if not (o["art"] == "strickschrift" and nur_text(img, o["box"]))]
    # Bilder ohne gedruckten Text einzeln ansehen: Das wird genauer als auf der ganzen Seite
    for o in [o for o in aus if o["art"] in ("schritt", "detail") and not o["bildtext"]][:6]:
        x1, y1, x2, y2 = o["box"]
        a = np.asarray(img)[int(y1 * img.height / 1000):int(y2 * img.height / 1000), int(x1 * img.width / 1000):int(x2 * img.width / 1000)]
        t = lesen(Image.fromarray(a), SATZ.format(f" bei diesem Absatz: „{o['stelle']}“" if o["stelle"] else ""), 120)
        o["text"] = t.strip("\"„“ \n").split("\n")[0][:240]
    return aus


def kontrolle(img, text):
    """Die ganze Seite noch einmal lesen: Hat das Zerlegen einen Textblock übersehen, steht er nur hier."""
    try:
        return uebersehen(text, lesen(img))
    except RuntimeError:                                      # verhakt: dann eben keine Kontrolle
        return []


def langsam(h, name, tu, meldung):
    """Solange das Modell arbeitet, geht alle zehn Sekunden ein Zeichen hinaus. Zuletzt kommt das Ergebnis."""
    sende = antwort(h)
    e = {}

    def arbeite():
        try:
            with dran():
                bereit()
                e[name] = tu()
        except Exception as x:
            print(name, type(x).__name__, x, flush=True)
            e["fehler"] = meldung
    t = threading.Thread(target=arbeite, daemon=True)
    t.start()
    try:
        while t.is_alive():
            sende({"wartet": True})
            t.join(10)
        sende(e)
    except (BrokenPipeError, ConnectionResetError):
        pass


def bilder(h, roh):
    """Bilder der Seite finden: Lage, Art und Text."""
    img = bild(roh)
    langsam(h, "bilder", lambda: suche(img), "Die Bilder konnten nicht gesucht werden.")


def pruefe(h, roh):
    """Foto und der schon gelesene Text. Die Kopfzeile X-Bild sagt, wie viele Bytes das Foto hat."""
    n = int(h.headers.get("X-Bild") or 0)
    if not 0 < n < len(roh):
        raise ValueError("X-Bild")
    img, text = bild(roh[:n]), roh[n:].decode()
    langsam(h, "fehlt", lambda: kontrolle(img, text), "Die Kontrolle hat nicht geklappt.")
