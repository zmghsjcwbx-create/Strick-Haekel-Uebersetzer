"""Speichert Meldungen und Prüfergebnisse im Container. Abholen kann sie nur, wer den Schlüssel hat (versand.py)."""
import base64, hashlib, hmac, io, json, os, re, shutil, subprocess, time, zipfile
from datetime import datetime
from pathlib import Path

DATEN = Path(os.environ.get("DATEN", "/data"))
ERG, MELD = DATEN / "pruefungen", DATEN / "meldungen"
SCHLUESSEL = Path(os.environ.get("SCHLUESSEL", "/data/schluessel"))
MAX_ZAHL = 500
ID = re.compile(r"\d{8}-\d{6}(-\d{3})?")


def schreibe(p, b):
    t = p.with_name(p.name + ".tmp")
    t.write_bytes(b)
    os.replace(t, p)


def speichere(d):
    if not isinstance(d, dict) or not ID.fullmatch(str(d.get("id", ""))) or not isinstance(d.get("zeilen"), list):
        raise ValueError("Angaben")
    o, bild = ERG / d["id"], d.pop("bild", None)
    b = base64.b64decode(bild.split(",", 1)[1]) if bild else None
    if b is not None and b[:3] != b"\xff\xd8\xff":
        raise ValueError("Bild")
    if not o.exists():
        ERG.mkdir(parents=True, exist_ok=True)
        if sum(1 for _ in ERG.iterdir()) >= MAX_ZAHL:
            raise ValueError("voll")
        o.mkdir()
    if b:
        schreibe(o / "bild.jpg", b)
    d.update(version=os.environ.get("VERSION_NAME"), modell=os.environ.get("MODELL", "qwen3.6:35b"), gespeichert=datetime.now().isoformat(timespec="microseconds"))
    schreibe(o / "ergebnis.json", json.dumps(d, ensure_ascii=False, indent=1).encode())
    return {"ok": True}


def melde(d):
    """Fehler, Wunsch, fehlender Begriff. Kommt dieselbe Meldung noch einmal, bleibt es bei der ersten."""
    if not isinstance(d, dict) or not ID.fullmatch(str(d.get("id", ""))) or not isinstance(d.get("text"), str) or not isinstance(d.get("art"), str):
        raise ValueError("Angaben")
    o, bild = MELD / d["id"], d.get("foto")
    if (o / "meldung.json").exists():
        return {"ok": True}
    b = base64.b64decode(bild.split(",", 1)[1]) if bild else None
    if b is not None and b[:3] != b"\xff\xd8\xff":
        raise ValueError("Bild")
    o.mkdir(parents=True, exist_ok=True)
    for alt in sorted(MELD.iterdir())[:-MAX_ZAHL]:       # die ältesten machen Platz
        shutil.rmtree(alt, ignore_errors=True)
    if b:
        schreibe(o / "bild.jpg", b)
    schreibe(o / "meldung.json", json.dumps({"id": d["id"], "art": d["art"][:60], "text": d["text"][:20000], "version": str(d.get("version", ""))[:20],
             "gespeichert": datetime.now().isoformat(timespec="microseconds")}, ensure_ascii=False, indent=1).encode())
    return {"ok": True}


def echt(pfad, kopf, roh):
    """Hat die Anfrage jemand mit dem Schlüssel geschickt?"""
    zeit = kopf.get("X-Zeit", "")
    soll = hmac.new(SCHLUESSEL.read_bytes().strip(), "\n".join([pfad, "", zeit, hashlib.sha256(roh).hexdigest()]).encode(), "sha256").hexdigest()
    return hmac.compare_digest(soll.encode(), kopf.get("X-Signatur", "").encode()) and zeit.isdigit() and abs(time.time() - int(zeit)) <= 300


def netz(kopf, roh):
    """Nur mit Schlüssel, liest nur: Welche iPads und iPhones kennt der Container, und was weist er ab?"""
    if not echt("/netz", kopf, roh):
        return None
    def ts(*b):
        return subprocess.run(["tailscale", "--socket=/tmp/tailscaled.sock", *b], capture_output=True, text=True, timeout=15).stdout
    d = json.loads(ts("status", "--json"))
    felder = ("DNSName", "OS", "Online", "Active", "CurAddr", "Relay", "RxBytes", "TxBytes", "LastHandshake", "Tags", "Expired")
    return {"geraete": [{k: p.get(k) for k in felder} for p in (d.get("Peer") or {}).values() if p.get("OS") in ("iOS", "macOS")],
            "abgewiesen": [z for z in ts("metrics", "print").splitlines() if "dropped" in z and not z.startswith("#")]}


def abholen(pfad, kopf, roh):
    """Nur mit Schlüssel. Herein: {id: gespeichert} der schon vorhandenen. Hinaus: bis zu 20 neue als ZIP."""
    if not echt(pfad, kopf, roh):
        return None
    ort, name = {"/abholen": (ERG, "ergebnis.json"), "/meldungen": (MELD, "meldung.json")}[pfad]
    da, p, n = json.loads(roh), io.BytesIO(), 0
    with zipfile.ZipFile(p, "w", zipfile.ZIP_STORED) as z:
        for o in sorted(ort.iterdir()) if ort.is_dir() else []:
            f = o / name
            if n >= 20 or not ID.fullmatch(o.name) or not f.is_file():
                continue
            b = f.read_bytes()
            if da.get(o.name) == json.loads(b)["gespeichert"]:
                continue
            z.writestr(f"{o.name}/{name}", b)
            if (o / "bild.jpg").is_file():
                z.write(o / "bild.jpg", f"{o.name}/bild.jpg")
            n += 1
    return p.getvalue()
