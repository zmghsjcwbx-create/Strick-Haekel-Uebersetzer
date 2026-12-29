"""Die Leseprogramme. Läuft je Programm als eigener Prozess, damit Speicher und Zeit getrennt messbar sind.
Eingabe: je Zeile JSON {"pfad","sprache"}; Ausgabe: je Zeile JSON {"text","sek","mb"}."""
import base64, io, json, math, os, re, resource, sys, time, urllib.error, urllib.request
import numpy as np
from PIL import Image
from bloecke import untereinander

NAMEN = {
    "tess_seite": "Tesseract wie auf der Seite",
    "tess": "Tesseract einfach",
    "rapid_s": "RapidOCR klein",
    "rapid_m": "RapidOCR mittel",
    "docling_tess": "Docling mit Tesseract",
    "docling_rapid": "Docling mit RapidOCR",
    "ki_qwen38": "Qwen 3.8 27B, ganze Seite",
    "ki_qwen38_sp": "Qwen 3.8 27B, nur Textblöcke",
    "ki_qwen36": "Qwen 3.6 35B, ganze Seite",
    "ki_qwen36_sp": "Qwen 3.6 35B, nur Textblöcke",
    "ki_gemma31": "Gemma 4 31B, ganze Seite",
    "ki_gemma31_sp": "Gemma 4 31B, nur Textblöcke",
    "ki_paddle": "PaddleOCR-VL 1.5, ganze Seite",
    "ki_paddle_sp": "PaddleOCR-VL 1.5, nur Textblöcke",
}
# Lesemodelle auf dem anderen Mac (Ollama, nur über Tailscale). Name dort:
KI = {"ki_qwen38": "qwen3.8-27b:latest", "ki_qwen36": "qwen3.6:35b", "ki_gemma31": "gemma4:31b-mlx",
      "ki_paddle": "hf.co/PaddlePaddle/PaddleOCR-VL-1.5-GGUF:latest"}
OLLAMA = os.environ.get("OLLAMA", "").rstrip("/")
AUFTRAG = ("Transcribe all text in this image exactly as printed, in reading order. The page may have several columns: "
           "finish one column before starting the next. Keep every number, abbreviation, asterisk, bracket and fraction "
           "exactly as printed. Do not translate, correct, summarize or add anything. "
           "Put each row or round of the pattern on its own line. Output only the text.")
TESS = {"en": "eng", "fr": "fra", "nl": "nld"}
ISO = {"en": "iso:en", "fr": "iso:fr", "nl": "iso:nl"}


# ---- Tesseract wie auf der Seite: Nachbau von ocrPage/findStrips/headEnd/prep aus index.html (5.13) ----
def grau(img):
    a = np.asarray(img.convert("RGB"), dtype=np.float32)
    return np.floor(a[..., 0] * .3 + a[..., 1] * .59 + a[..., 2] * .11).astype(np.uint8)


def spalten(g):
    H, W = g.shape
    y0, S = int(H * .3), 12
    bh, sw = int(H * .95) - y0, math.ceil(W / 12)
    E = np.zeros((bh, W), bool)
    E[:, 1:] = np.abs(np.diff(g[y0:y0 + bh].astype(np.int16), axis=1)) > 40
    laeufe = []                                   # zusammenhängende Höhen: Textzeilen niedrig, Fotos hoch
    for s in range(S):
        voll = np.concatenate(([False], E[:, s * sw:(s + 1) * sw].sum(axis=1) > 1, [False])).astype(int)
        for a, b in zip(np.flatnonzero(np.diff(voll) == 1), np.flatnonzero(np.diff(voll) == -1)):
            if b - a > 3:
                laeufe.append((s, a, b))
    hs = sorted(b - a for _, a, b in laeufe if b - a < H * .06)
    if not hs:
        return [(0, W)]
    th = max(5, int(hs[len(hs) // 2]))

    def zaehle(maske):
        M = E.copy()
        if maske:
            for s, a, b in laeufe:
                if b - a > th * 5:
                    M[a:b, s * sw:(s + 1) * sw] = False
        z = [M[y:y + th].sum(axis=0) > 1 for y in range(0, bh, th)]
        return [a for a in z if a.sum() > 4]

    tinte = zaehle(True)
    if len(tinte) < 4:
        tinte = zaehle(False)
    n = len(tinte)
    if n < 4:
        return [(0, W)]
    summe, grenze = np.sum(tinte, axis=0), int(n * .05)
    min_l = max(5, int(W * .005 + .5), th * (.6 if n >= 30 else .95))
    out, start, lauf = [], -1, 0
    for x in range(W + 1):
        if x < W and summe[x] <= grenze:
            lauf += 1
        else:
            if lauf >= min_l or start < 0:
                if start >= 0:
                    out.append((start, x - lauf))
                start = x
            lauf = 0
    if 0 <= start < W:
        out.append((start, W))

    def schwach(s):
        return s[1] - s[0] < W * .1 or sum(a[s[0]:s[1]].any() for a in tinte) < 3

    while len(out) > 1 and (i := next((i for i, s in enumerate(out) if schwach(s)), -1)) >= 0:
        l = out[i][0] - out[i - 1][1] if i else math.inf
        r = out[i + 1][0] - out[i][1] if i < len(out) - 1 else math.inf
        j = i - 1 if l <= r else i
        out[j:j + 2] = [(out[j][0], out[j + 1][1])]
    return out


def kopf_ende(g, s):
    """Letzte Zeile, die quer über eine Spaltenlücke läuft (Titel, Material); 0 = kein Kopf."""
    H, W = g.shape
    E = np.zeros((H, W), bool)
    E[:, 1:] = np.abs(np.diff(g.astype(np.int16), axis=1)) > 40
    quer = np.zeros(H, bool)
    for (_, a), (b, _) in zip(s, s[1:]):
        quer |= E[:, a + 1:b - 1].sum(axis=1) > 1
    y = np.flatnonzero(quer[:int(H * .3) + 1])
    if not len(y):
        return 0
    y = int(y[-1])
    rest = E[y + 1:min(H - 1, y + math.ceil(H * .02)) + 1].sum(axis=1)
    return y + 1 + int(np.argmin(rest)) if len(rest) else y + 1


def aufbereiten(img, kasten, k):
    t = img.crop(tuple(round(v) for v in kasten))
    t = t.resize((max(1, round(t.width * k)), max(1, round(t.height * k))), Image.BICUBIC)
    g = grau(t)
    summe = np.cumsum(np.bincount(g.ravel(), minlength=256))
    lo = int(np.searchsorted(summe, g.size * .01))
    hi = 255 - int(np.searchsorted(np.cumsum(np.bincount(g.ravel(), minlength=256)[::-1]), g.size * .01))
    return Image.fromarray(np.clip((g.astype(np.float32) - lo) * 255 / max(1, hi - lo), 0, 255).astype(np.uint8))


def lade_tesseract(seite):
    import tesserocr
    offen = {}

    def api(sprache):
        if sprache not in offen:
            offen[sprache] = tesserocr.PyTessBaseAPI(
                path=os.environ["TESSDATA_PREFIX"], lang=sprache, oem=tesserocr.OEM.LSTM_ONLY)
        return offen[sprache]

    def lies(a, bild, psm):
        a.SetPageSegMode(psm)
        a.SetImage(bild)
        return a.GetUTF8Text()

    def einfach(img, sprache):
        return lies(api(TESS[sprache]), img, tesserocr.PSM.AUTO)

    def wie_seite(img, sprache):
        a = api("eng+fra+nld")
        W, H = img.size
        k = min(1, 1200 / W)
        klein = img.resize((round(W * k), round(H * k)), Image.BILINEAR) if k < 1 else img
        g = grau(klein)
        s = spalten(g)
        if len(s) >= 2:
            oben = kopf_ende(g, s) / k
            teile = [((0, 0, W, oben), max(1, min(2.5, 2400 / max(W, H))))] if oben > H * .01 else []
            teile += [((x0 / k, oben, x1 / k, H), max(1, min(4, 900 / ((x1 - x0) / k)))) for x0, x1 in s]
            return "\n\n".join(lies(a, aufbereiten(img, kasten, f), tesserocr.PSM.SINGLE_COLUMN) for kasten, f in teile)
        return lies(a, aufbereiten(img, (0, 0, W, H), max(1, min(2.5, 2400 / max(W, H)))), tesserocr.PSM.SINGLE_BLOCK)

    return wie_seite if seite else einfach


# ---- RapidOCR liefert einzelne Textstücke; hier kommen sie in Lesereihenfolge ----
def in_zeilen(st):
    zeilen = []
    for b in sorted(st, key=lambda b: (b[1] + b[3]) / 2):
        m, z = (b[1] + b[3]) / 2, zeilen[-1] if zeilen else None
        if z and abs(m - z["m"]) < .5 * min(b[3] - b[1], z["h"]):
            z["t"].append(b)
        else:
            zeilen.append({"m": m, "h": b[3] - b[1], "t": [b]})
    return [" ".join(b[4] for b in sorted(z["t"], key=lambda b: b[0])) for z in zeilen]


def ordne(st, W):
    """st: (x0, y0, x1, y1, text). Breite Zeilen trennen Abschnitte, dazwischen Spalten von links nach rechts."""
    aus, block = [], []

    def leeren():
        if not block:
            return
        gross = sorted((b[0], b[2]) for b in block if b[2] - b[0] >= W * .12)
        schnitte, ende = [], None
        for a, b in gross:
            if ende is not None and a - ende >= W * .015:
                schnitte.append((a + ende) / 2)
            ende = b if ende is None else max(ende, b)
        grenzen = [-1e9, *schnitte, 1e9]
        gruppen = [[b for b in block if l <= (b[0] + b[2]) / 2 < r] for l, r in zip(grenzen, grenzen[1:])]
        if len(gruppen) > 1 and min(map(len, gruppen)) < 3:
            gruppen = [list(block)]
        for g in gruppen:
            aus.extend(in_zeilen(g))
            aus.append("")
        block.clear()

    for b in sorted(st, key=lambda b: b[1]):
        if b[2] - b[0] >= W * .55:
            leeren()
            aus.append(b[4])
        else:
            block.append(b)
    leeren()
    return "\n".join(aus).strip()


def lade_rapid(groesse):
    from rapidocr import ModelType, RapidOCR
    m = {"klein": ModelType.SMALL, "mittel": ModelType.MEDIUM}[groesse]
    r = RapidOCR(params={"Det.model_type": m, "Rec.model_type": m, "Global.log_level": "warning"})

    def lies(img, sprache):
        e = r(np.asarray(img)[:, :, ::-1])
        if e.boxes is None:
            return ""
        return ordne([(b[:, 0].min(), b[:, 1].min(), b[:, 0].max(), b[:, 1].max(), t)
                      for b, t in zip(np.asarray(e.boxes), e.txts)], img.width)
    return lies


def lade_docling(art):
    from io import BytesIO
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import DocumentStream, InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions, RapidOcrOptions, TesseractOcrOptions
    from docling.document_converter import DocumentConverter, ImageFormatOption
    offen = {}

    def lies(img, sprache):
        if sprache not in offen:
            o = PdfPipelineOptions()
            o.do_ocr = True
            o.accelerator_options = AcceleratorOptions(device=AcceleratorDevice.CPU, num_threads=os.cpu_count() or 4)
            o.ocr_options = (TesseractOcrOptions(lang=[TESS[sprache]], path=os.environ["TESSDATA_PREFIX"])
                             if art == "tess" else RapidOcrOptions(lang=[ISO[sprache]]))
            o.ocr_options.force_full_page_ocr = True
            offen[sprache] = DocumentConverter(allowed_formats=[InputFormat.IMAGE],
                                               format_options={InputFormat.IMAGE: ImageFormatOption(pipeline_options=o)})
        puffer = BytesIO()
        img.save(puffer, "PNG")
        puffer.seek(0)
        d = offen[sprache].convert(DocumentStream(name="bild.png", stream=puffer)).document
        return d.export_to_text(traverse_pictures=True)
    return lies


BRUCH = {"1/4": "¼", "1/2": "½", "3/4": "¾", "1/3": "⅓", "2/3": "⅔", "1/8": "⅛"}


def ohne_formeln(t):
    """PaddleOCR-VL schreibt Brüche und Hochgestelltes als Formel: \\(\\frac{1}{4}\\) wird ¼."""
    t = re.sub(r"\\[dt]?frac\{(\d+)\}\{(\d+)\}", lambda m: BRUCH.get(f"{m[1]}/{m[2]}", f" {m[1]}/{m[2]}"), t)
    return re.sub(r"\^\{?\s*(?:\\(?:text|mathrm)\{)?([\w/]+)\}*", r"\1", re.sub(r"\\\(\s*|\s*\\\)|\$", "", t).replace("³/4", "¾").replace("¹/4", "¼").replace("¹/2", "½"))


def lade_ki(modell, je_spalte):
    if not OLLAMA:
        raise RuntimeError("Adresse des anderen Mac fehlt (OLLAMA).")

    paddle = "paddleocr" in modell.lower()        # kennt nur feste Aufträge und liest am besten einzelne Blöcke

    def frage(bild):
        puffer = io.BytesIO()
        bild.save(puffer, "PNG")
        d = {"model": modell, "stream": False, "think": False, "keep_alive": "10m",
             "options": {"temperature": 0, "num_ctx": 16384, "num_predict": 6000},
             "messages": [{"role": "user", "content": "OCR:" if paddle else AUFTRAG, "images": [base64.b64encode(puffer.getvalue()).decode()]}]}
        a = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(d).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(a, timeout=900) as r:
            e = json.load(r)
        if e.get("done_reason") == "length":
            raise RuntimeError("Das Modell hat kein Ende gefunden (Wiederholung).")
        t = e["message"]["content"].strip()
        return ohne_formeln(t) if paddle else t

    def lies(img, sprache):
        if not je_spalte:
            return frage(img)
        # Textblöcke ohne Fotos untereinander gesetzt; „spalten“ schneidet bei großen Fotos durch den Text
        aus, fehler = [], None
        for b in untereinander(img, 1 if paddle else 1500) or [img]:
            try:
                aus.append(frage(b))
            except (RuntimeError, urllib.error.HTTPError) as e:      # z. B. ein kleines Bildchen: nur diesen Block auslassen
                fehler = e
        if fehler and not any(aus):
            raise fehler
        return "\n\n".join(aus)
    return lies


def lade(name):
    if name.startswith("ki_"):
        return lade_ki(KI[name.removesuffix("_sp")], name.endswith("_sp"))
    return {"tess_seite": lambda: lade_tesseract(True), "tess": lambda: lade_tesseract(False),
            "rapid_s": lambda: lade_rapid("klein"), "rapid_m": lambda: lade_rapid("mittel"),
            "docling_tess": lambda: lade_docling("tess"), "docling_rapid": lambda: lade_docling("rapid")}[name]()


def probebild():
    from PIL import ImageDraw, ImageFont
    b = Image.new("RGB", (900, 300), "white")
    ImageDraw.Draw(b).multiline_text((40, 40), "Row 1 (RS): *K2, p2; rep from * to end.\nRow 2: k2tog, yo, ssk.",
                                     fill="black", font=ImageFont.load_default(34), spacing=20)
    return b


def spitze_mb():
    v = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return round(v / (1024 * 1024 if sys.platform == "darwin" else 1024))


def arbeite(name, ein, aus):
    def sende(d):
        aus.write(json.dumps(d, ensure_ascii=False) + "\n")
        aus.flush()
    t = time.perf_counter()
    lies = lade(name)
    gewaermt = set()
    sende({"bereit": round(time.perf_counter() - t, 2)})
    for z in ein:
        a = json.loads(z)
        try:
            if a["sprache"] not in gewaermt:      # Anlaufzeit nicht mitmessen
                lies(probebild(), a["sprache"])
                gewaermt.add(a["sprache"])
            with Image.open(a["pfad"]) as b:
                b = b.convert("RGB")
            t = time.perf_counter()
            text = lies(b, a["sprache"])
            sende({"text": text.strip(), "sek": round(time.perf_counter() - t, 2), "mb": None if name.startswith("ki_") else spitze_mb()})
        except Exception as e:
            sende({"fehler": f"{type(e).__name__}: {e}"[:300]})


if __name__ == "__main__":
    if sys.argv[1] == "--vorladen":
        for n in sys.argv[2:] or [n for n in NAMEN if not n.startswith("ki_")]:
            lies = lade(n)
            for s in TESS:
                text = lies(probebild(), s)
            print(n, "->", repr(text[:80]), flush=True)
            if "row" not in text.lower():
                sys.exit(f"{n} hat das Probebild nicht gelesen")
    else:
        # Manche Programme schreiben Meldungen auf die Ausgabe: die echte Ausgabe beiseitelegen
        echt = os.fdopen(os.dup(1), "w", encoding="utf-8")
        os.dup2(2, 1)
        arbeite(sys.argv[1], sys.stdin, echt)
