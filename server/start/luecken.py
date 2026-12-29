"""Findet Absätze, die das Modell beim Lesen ausgelassen hat: Jede gedruckte Zeile muss im Text wieder vorkommen.
`luecken` vergleicht nur die Länge und ist bloß ein Verdacht. Was fehlt und wohin es gehört, zeigt erst das zweite Lesen (`ergaenzen`)."""
import difflib, re
from collections import Counter
import numpy as np
from PIL import Image

JE = 2.45            # Zeichen je Zeilenhöhe Breite


def gedruckt(bild, zeilen):
    """Ohne Zeilen, die in Wahrheit Fotostruktur sind (Maschenbild): Dort hat das Papier keine einheitliche Farbe.
    Wichtig, weil das Modell zu einem Foto ohne Text gern eine Strickreihe erfindet."""
    a, q = np.asarray(bild.convert("L")), []
    for x0, y0, x1, y1, _ in zeilen:
        b = a[int(y0):int(y1), int(x0):int(x1)]
        q.append(np.convolve(np.bincount(b.ravel(), minlength=256), np.ones(25), "same").max() / b.size if b.size else 0)
    return [z for i, z in enumerate(zeilen) if np.median(q[max(0, i - 2):i + 3]) >= .3]


def bekannt(text, neu):
    """Kommt in der zweiten Lesung etwas aus der ersten vor? Sonst ist nicht zu prüfen, ob sie erfunden ist."""
    w = lambda t: re.findall(r"[^\W_]+", t.lower())
    A, B = w(text), w(neu)
    return len(set(zip(A, A[1:], A[2:])) & set(zip(B, B[1:], B[2:]))) >= 4


def luecken(zeilen, text):
    """zeilen: [(x0,y0,x1,y1,Länge)] von oben nach unten. Ergebnis: [(erste Zeile, letzte Zeile, Stelle im Text)]."""
    if not zeilen or not text.strip():
        return []
    je = JE
    for _ in range(2):                                            # Schrift läuft je Seite anders weit
        weg, ende, anf = _abgleich(zeilen, text, je)
        q = [(ende[k] - anf[j]) / z[4] for z, (j, k) in zip(zeilen, weg) if j is not None and z[4] > 6]
        je = min(3, max(2, float(np.median(q)))) if len(q) > 4 else JE
    aus = []
    for i, (j, k) in enumerate(weg):
        if j is not None: continue
        if aus and aus[-1][1] == i - 1: aus[-1][1] = i
        else: aus.append([i, i, k])
    return [(a, b, int(ende[k])) for a, b, k in aus if b > a and sum(z[4] for z in zeilen[a:b + 1]) * je >= 45]


def _abgleich(zeilen, text, je):
    """Ordnet jeder gedruckten Zeile die Wörter j bis k zu, die zusammen am besten passen; (None, k): kommt nicht vor."""
    W = [(m.start(), m.end()) for m in re.finditer(r"\S+", text)]
    n, z = len(W) + 1, np.arange(len(W) + 1)
    ende = np.array([0] + [b for _, b in W], float); anf = np.array([a for a, _ in W] + [len(text)], float)
    um = np.array([True] + ["\n" in text[W[i][1]:W[i + 1][0]] if i + 1 < n - 1 else True for i in range(n - 1)])
    nl = np.cumsum(um)
    lang = ende[None, :] - anf[:, None]                           # Zeichen von Wort j bis Wort k
    drin = np.maximum(0, nl[None, :] - um[None, :] - nl[:, None])  # Umbrüche mitten darin
    grund = np.where(lang > 0, 10. * drin + np.where(um, 0, 3)[None, :], np.inf)

    def frei(f):                                                  # Wörter ohne gedruckte Zeile
        g = f - .7 * ende; m = np.minimum.accumulate(g)
        return m + .7 * ende, np.maximum.accumulate(np.where(g <= m, z, 0))
    M, a = frei(np.where(z == 0, 0., np.inf)); S = np.full(n, np.inf); spur = [(None, None, None, a)]
    for *_, l in zeilen:
        e = je * l
        am = np.minimum(M, S); ausS = S < M                       # davor gelesen oder davor ausgelassen
        s = am[:, None] + grund + np.abs(lang - e) * (lang < 2.2 * e + 12) + np.where(lang < 2.2 * e + 12, 0, np.inf)
        j = s.argmin(axis=0); neu, a = frei(s[j, z])
        auf, weiter = M + 18 + .45 * e, S + .45 * e               # eine Lücke beginnen ist teuer, sie fortsetzen nicht
        spur.append((j, ausS, weiter < auf, a)); M, S = neu, np.minimum(auf, weiter)
    k, lage, aus = n - 1, bool(S[-1] < M[-1]), []
    for i in range(len(zeilen), 0, -1):
        j, ausS, weiter, a = spur[i]
        if lage:
            aus.append((None, k)); lage = bool(weiter[k])
        else:
            k = int(a[k]); q = int(j[k]); aus.append((q, k)); lage, k = bool(ausS[q]), q
    return aus[::-1], ende, anf


def ergaenzen(text, neu):
    """Vergleicht zwei Lesungen Wort für Wort. Was nur in der zweiten steht (ab acht Wörtern), kommt zeilenweise an seine Stelle.
    Ergebnis: (Text, [eingefügte Stücke])."""
    w = lambda t: [(m.group().lower(), m.start(), m.end()) for m in re.finditer(r"[^\W_]+", t)]
    A, B = w(text), w(neu)
    p = lambda l: Counter(zip([x[0] for x in l], [x[0] for x in l][1:]))
    mehr = p(B) - p(A)                                            # Strickreihen wiederholen sich: zählen, nicht nur nachsehen
    rein = []
    for art, a0, a1, b0, b1 in difflib.SequenceMatcher(None, [x[0] for x in A], [x[0] for x in B], autojunk=False).get_opcodes():
        if art == "equal" or (b1 - b0) - (a1 - a0) < 8: continue
        q = p(B[b0:b1])
        if sum((q & mehr).values()) <= .6 * sum(q.values()): continue         # steht schon woanders im Text
        von, bis = neu.rfind("\n", 0, B[b0][1]) + 1, neu.find("\n", B[b1 - 1][2])
        # Angefangene Zeile: nur mitnehmen, was wirklich fehlt
        if sum(x[1] >= von for x in B[:b0]) > 2: von = B[b0][1]
        if bis < 0 or sum(x[2] <= bis for x in B[b1:]) > 2: bis = B[b1 - 1][2]
        while bis < len(neu) and neu[bis] in ".,;:)]*": bis += 1
        stueck = neu[von:bis].strip()
        # Lose Maße aus einer Schnittzeichnung sind kein Absatz (Tabellenzeilen haben Wort und mehrere Zahlen)
        o = [re.findall(r"[^\W_]+", l) for l in stueck.split("\n")]
        if sum(x.isdigit() for l in o for x in l) >= .5 * sum(map(len, o)) and not any(l and not l[0].isdigit() and sum(x.isdigit() for x in l) > 2 for l in o): continue
        rein.append((A[a0 - 1][2] if a0 else 0, stueck))
    for s, n in reversed(rein):
        while 0 < s < len(text) and text[s] in ".,;:)]*": s += 1
        text = (text[:s].rstrip() + "\n\n" + n + "\n\n" + text[s:].lstrip()).strip()
    return text, [n for _, n in rein]


def uebersehen(text, ganz):
    """Vergleicht den Text aus den Blöcken mit einer Lesung der ganzen Seite: Was fehlt, und zwischen welchen Wörtern steht es dort?
    Die Reihenfolge ist egal, die Spalten kommen oft anders. Nur Vorschläge, eingesetzt wird nichts."""
    if not bekannt(text, ganz):
        return []
    glatt = lambda x: re.sub(r"^s[l1i|t]{0,2}yo$", "sl1yo", x.lower())
    w = lambda t: [(glatt(m.group()), m.start(), m.end()) for m in re.finditer(r"[^\W_]+", t)]
    A, B = [x[0] for x in w(text)], w(ganz)
    paare, W = set(zip(A, A[1:])), [x[0] for x in B]
    p = [q in paare for q in zip(W, W[1:])]
    neu = [not ((i and p[i - 1]) or (i < len(p) and p[i])) for i in range(len(W))]
    L, i = [], 0
    while i < len(W):
        if not neu[i]:
            i += 1
            continue
        e = i                                                 # bekannte Wortpaare dazwischen („k2, p2“) gehören dazu
        for j in range(i + 1, len(W)):
            if neu[j]:
                e = j
            elif j - e > 4:
                break
        n, a, b = sum(neu[i:e + 1]), i, e
        i = e + 1
        if n < 8 or n < .5 * (e - a):
            continue
        # Dazwischen eine Wendung, die auch woanders steht („in black yarn using 4 mm needles“)? Dann ist es ein einziges Stück
        d = W[L[-1][1] + 1:a] if L else []
        if L and (len(d) < 15 or f" {' '.join(d)} " not in f" {' '.join(A)} "):
            L[-1][1] = b
        else:
            L.append([a, b])
    aus = []
    for a, b in L:
        # Bis zum Satzanfang und Satzende, wenn sie nahe sind
        von = max([m.end() for m in re.finditer(r"[.!?]\s+|\n\s*\n|\n(?=[A-Z0-9])|^", ganz) if m.end() <= B[a][1]])
        bis = min([m.end() for m in re.finditer(r"[.!?](?=\s)|(?=\n\s*\n)|$", ganz) if m.end() >= B[b][2]])
        if sum(von <= x[1] < B[a][1] for x in B) > 14: von = B[a][1]
        if sum(B[b][2] < x[2] <= bis for x in B) > 14: bis = B[b][2]
        # Maße einer Zeichnung direkt unter dem Absatz gehören nicht dazu
        z = ganz[von:bis].rstrip().split("\n")
        k = next((k for k in range(len(z), 0, -1) if len(re.findall(r"[^\W_]+", z[k - 1])) > 4 or re.search(r"[.!?]$", z[k - 1])), 0)
        if len(z) - k > 3 and 2 * sum(bool(re.match(r"\W*(?:\d|\w$)", x)) for x in z[k:]) >= len(z) - k:
            bis = von + len("\n".join(z[:k]))
        stueck = ganz[von:bis].strip()
        # Beschriftungen von Zeichnungen und Strickschriften: nur kurze Zeilen oder lose Maße (Tabellenzeilen haben Wort und Zahlen)
        l = [re.findall(r"[^\W_]+", x) for x in stueck.split("\n")]
        zahl = [sum(y.isdigit() for y in x) for x in l]
        if max(map(len, l)) < 7 and sum(len(x) > 4 for x in l) < 2 or sum(zahl) >= .5 * sum(map(len, l)) and not any(
                x and not x[0].isdigit() and z > 2 for x, z in zip(l, zahl)):
            continue
        o = lambda t: re.findall(r"[^\W_]+", t)
        # Kästchen einer Strickschrift („V - V - A V 21“): fast nur einzelne, immer gleiche Zeichen
        k = [x for x in o(stueck) if not x.isdigit()]
        if len(k) > 7 and sum(len(x) == 1 for x in k) > .7 * len(k) and len(set(k)) < 8:
            continue
        aus.append({"text": stueck, "nach": " ".join(o(ganz[:von])[-8:]), "vor": " ".join(o(ganz[bis:])[:8])})
    return aus[:4]


def haelften(bild, zeilen):
    """Bildteil zwischen zwei Zeilen nahe der Mitte teilen: Das Modell sieht dann etwas anderes und lässt nicht dasselbe aus."""
    m = min(range(1, len(zeilen)), key=lambda i: abs(zeilen[i][1] - bild.height / 2) - 3 * max(0, zeilen[i][1] - max(z[3] for z in zeilen[:i])), default=0)
    y = round((max(z[3] for z in zeilen[:m]) + zeilen[m][1]) / 2) if m else 0
    if not 40 < y < bild.height - 40: return [bild]
    a = np.asarray(bild)
    return [Image.fromarray(a[:y]), Image.fromarray(a[y:])]
