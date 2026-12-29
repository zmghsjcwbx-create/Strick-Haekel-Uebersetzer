"""Findet die Textblöcke einer Heftseite, auch neben Fotos und auf Doppelseiten, und ordnet sie in Lesereihenfolge."""
import numpy as np

def _teile(E, luecke):
    """Zusammenhängende Flecken; waagerechte Lücken bis `luecke` gelten als verbunden. Liefert Kästen x0,y0,x1,y1,Tinte."""
    H, W = E.shape
    eltern, box = [], []
    def wurzel(i):
        while eltern[i] != i:
            eltern[i] = eltern[eltern[i]]; i = eltern[i]
        return i
    vor = []
    for y in range(H):
        x = np.flatnonzero(E[y])
        akt = []
        if len(x):
            br = np.flatnonzero(np.diff(x) > luecke + 1)
            a = x[np.concatenate(([0], br + 1))]; b = x[np.concatenate((br, [len(x) - 1]))]
            anz = np.diff(np.concatenate(([0], br + 1, [len(x)])))
            j = 0
            for x0, x1, n in zip(a.tolist(), b.tolist(), anz.tolist()):
                i = len(eltern); eltern.append(i); box.append([x0, y, x1 + 1, y + 1, n])
                while j < len(vor) and vor[j][1] < x0 - 1: j += 1
                q = j
                while q < len(vor) and vor[q][0] <= x1 + 1:
                    r, s = wurzel(vor[q][2]), wurzel(i)
                    if r != s:
                        eltern[s] = r; p, t = box[r], box[s]
                        box[r] = [min(p[0], t[0]), min(p[1], t[1]), max(p[2], t[2]), max(p[3], t[3]), p[4] + t[4]]
                    q += 1
                akt.append((x0, x1, i))
        vor = akt
    return [tuple(box[i]) for i in range(len(eltern)) if eltern[i] == i]


def bloecke(g):
    """Textblöcke in Lesereihenfolge als Kästen (x0,y0,x1,y1) und die Zeilenhöhe; leer, wenn nichts Brauchbares gefunden wird."""
    return _beste(g)[:2]


def _beste(g):
    # Erst das Bild, wie es ist. Aufgehellt und mit schwächeren Kanten nur, wenn dabei deutlich mehr Text herauskommt:
    # Auf hellen Buchfotos würde beides nur Papier und Schatten hervorheben
    lo, hi = np.percentile(g, (1, 99))
    hell = np.clip((g - lo) * (255 / max(40, hi - lo)), 0, 255).astype(np.uint8)
    best = ([], 0, 0, [])
    for b, s in ((g, 30), (hell, 30), (hell, 20), (hell, 12)):
        e = _suche(b, s)
        if e[2] > best[2] * 1.25: best = e
    return best


def _suche(g, s):
    H, W = g.shape; d = g.astype(np.int16)
    E = np.zeros((H, W), bool)
    E[:, 1:] |= np.abs(np.diff(d, axis=1)) > s; E[1:] |= np.abs(np.diff(d, axis=0)) > s
    def ohne_linien(E, l):
        """Trennlinien, Rahmen und Fotokanten entfernen: lange ununterbrochene Striche, viel länger als Buchstaben."""
        E = E.copy()
        for M, ll in ((E.T, l), (E, l * 4)):
            for z in M:
                x = np.flatnonzero(np.diff(np.concatenate(([0], z.astype(np.int8), [0]))))
                for a, b in zip(x[::2], x[1::2]):
                    if b - a > ll: z[a:b] = False
        return E
    def zerlege(t):
        """Eng gesetzte Zeilen, die sich berühren, an den hellen Zeilen dazwischen trennen; None, wenn es kein Text ist."""
        x0, y0, x1, y1, _ = t; p = E[y0:y1, x0:x1].sum(axis=1).astype(float)
        hoch = np.array([p[max(0, y - th):y + th].max() for y in range(len(p))])
        v = np.diff(np.concatenate(([0], (p > hoch * .3).astype(int), [0]))); a, b = np.flatnonzero(v == 1), np.flatnonzero(v == -1)
        gut = [(i, j) for i, j in zip(a, b) if th * .4 <= j - i <= th * 1.5]
        if len(gut) < 2 or sum(j - i for i, j in gut) < .8 * sum(j - i for i, j in zip(a, b)): return None
        aus = []
        for i, j in gut:
            i, j = max(0, i - 1), min(y1 - y0, j + 1); x = np.flatnonzero(E[y0 + i:y0 + j, x0:x1].any(axis=0))
            for q in np.split(x, np.flatnonzero(np.diff(x) > th * .9) + 1): aus.append((x0 + int(q[0]), y0 + int(i), x0 + int(q[-1]) + 1, y0 + int(j), int(E[y0 + i:y0 + j, x0 + q[0]:x0 + q[-1] + 1].sum())))
        return aus
    def ruhig(b):
        """Anteil des gleichmäßigen Untergrunds: bei Text hoch, in Fotos niedrig."""
        p = round(th * .5)
        h = np.bincount(g[max(0, b[1] - p):b[3] + p, max(0, b[0] - p):b[2] + p].ravel(), minlength=256); f = np.convolve(h, np.ones(25), "same")
        return f.max() / h.sum()
    def hoehe(T):
        l = sorted((t[3] - t[1], t[2] - t[0]) for t in T if 5 <= t[3] - t[1] <= 40 and t[2] - t[0] > 3 * (t[3] - t[1]))
        ges = sum(w for _, w in l); s = 0
        for h, w in l:
            s += w
            if s * 2 >= ges: return h
        return 0
    th = hoehe(_teile(E, 5))
    if not th: return [], 0, 0, []
    E = ohne_linien(E, round(th * 2.6))
    T = []
    for t in _teile(E, max(4, round(th * .55))):
        T += (t[3] - t[1] > th * 1.7 and t[2] - t[0] > th * 2 and zerlege(t)) or [t]
    gross = [t for t in T if t[3] - t[1] > th * 6 and t[2] - t[0] > th * 6 and t[4] > .04 * (t[2] - t[0]) * (t[3] - t[1])]
    drin = lambda t: any(b[0] - 2 <= t[0] and t[2] <= b[2] + 2 and b[1] - 2 <= t[1] and t[3] <= b[3] + 2 for b in gross)
    Z = sorted((t for t in T if max(4, th * .45) <= t[3] - t[1] <= th * 6 and t[2] - t[0] >= th * .6 and t[4] > .12 * (t[2] - t[0]) * (t[3] - t[1]) and not drin(t)), key=lambda t: t[1])
    # Titel oben auf der Seite in dünner Zierschrift: wenig Tinte im großen Kasten. Zählt nur, wenn daneben schon ein großes Wort derselben Zeile steht
    for t in T:
        h = t[3] - t[1]
        if t in Z or t[1] > H * .25 or not (th * 2.5 < h <= th * 6 and t[2] - t[0] > h * 1.5 and t[4] > .03 * (t[2] - t[0]) * h) or drin(t): continue
        if any(z[3] - z[1] > th * 2 and min(z[3], t[3]) - max(z[1], t[1]) > .6 * min(z[3] - z[1], h) and 0 <= max(z[0] - t[2], t[0] - z[2]) < .7 * min(z[3] - z[1], h) for z in Z): Z.append(t)
    Z.sort(key=lambda t: t[1])
    # Weite Wortabstände (Blocksatz, große Titel) schließen, echte Spaltenlücken nicht.
    # M merkt sich die möglichen Paare, sonst würde nach jeder Verbindung alles mit allem neu verglichen
    if Z:
        A = np.array(Z, dtype=np.int64); da = np.ones(len(A), bool)
        def nah(a, b):
            h = np.minimum(a[..., 3] - a[..., 1], b[..., 3] - b[..., 1]); l = b[..., 0] - a[..., 2]
            v = np.minimum(a[..., 3], b[..., 3]) - np.maximum(a[..., 1], b[..., 1])
            return (l >= 0) & (v >= .5 * h) & (((h > th * 1.7) & (l < .7 * h)) | (l < th * 2))
        M = nah(A[:, None], A[None]); np.fill_diagonal(M, False)
        def partner(i):
            a = A[i]
            for j in np.flatnonzero(M[i]):
                b = A[j]; l = b[0] - a[2]; h = min(a[3] - a[1], b[3] - b[1])
                if h > th * 1.7 and l < .7 * h: return j
                q = A[da & (A[:, 0] < a[2] - th) & (A[:, 2] > b[0] + th)]
                o, u = a[1] - q[:, 3] + th * .6, q[:, 1] - a[3] + th * .6
                o, u = ((0 <= o) & (o < th * 6)).sum(), ((0 <= u) & (u < th * 6)).sum()
                if o + u >= 3 or (o and u): return j
        while True:
            i, j = next(((i, j) for i in np.flatnonzero(M.any(axis=1)) for j in [partner(i)] if j is not None), (None, None))
            if i is None: break
            a, b = A[i], A[j]; A[i] = (a[0], min(a[1], b[1]), b[2], max(a[3], b[3]), a[4] + b[4]); da[j] = False
            M[i], M[:, i] = nah(A[i], A) & da, nah(A, A[i]) & da; M[i, i] = False; M[j] = False; M[:, j] = False
        Z = [tuple(t) for t in A[da].tolist()]
    Z.sort(key=lambda t: t[1])
    n = len(Z); el = list(range(n))
    def w(i):
        while el[i] != i: el[i] = el[el[i]]; i = el[i]
        return i
    ub = lambda a, b: min(a[2], b[2]) - max(a[0], b[0])
    unten = [[] for _ in Z]; oben = [[] for _ in Z]
    A = np.array(Z, dtype=np.int64).reshape(-1, 5)
    for i, a in enumerate(Z):
        l = A[:, 1] - a[3]
        for j in np.flatnonzero((A[:, 1] > a[1] + th * .5) & (-th * .6 < l) & (l < th * 1.1) & (np.minimum(A[:, 2], a[2]) > np.maximum(A[:, 0], a[0]))).tolist():
            if j != i: unten[i].append(j); oben[j].append(i)
    def geteilt(l):   # mehrere Stücke derselben Zeile mit breiter Lücke dazwischen: Spalten
        l = sorted((Z[k] for k in l), key=lambda t: t[0])
        return any(min(p[3], q[3]) - max(p[1], q[1]) > 0 and q[0] - p[2] > th * 1.0 for p, q in zip(l, l[1:]))
    for i in range(n):
        for j in unten[i]:
            a, b = Z[i], Z[j]
            if ub(a, b) < .5 * min(a[2] - a[0], b[2] - b[0]) or geteilt(unten[i]) or geteilt(oben[j]): continue
            if max(a[3] - a[1], b[3] - b[1]) > 1.9 * min(a[3] - a[1], b[3] - b[1]) + 2: continue
            el[w(i)] = w(j)
    G = {}
    for i in range(n): G.setdefault(w(i), []).append(Z[i])
    # Steht die oberste Zeile weit über die Spalte hinaus, unter der sie hängt, und dort steht noch eine andere Spalte: Kopfzeile, eigener Block
    L = list(G.values())
    for l in list(L):
        o = min(l, key=lambda t: t[1]); u = [t for t in l if t[1] > o[3] - th * .3]
        if len(u) < 4 or len(u) + 1 != len(l): continue
        x0, x1 = min(t[0] for t in u), max(t[2] for t in u)
        for a, b in ((o[0], x0), (x1, o[2])):
            if b - a > th * 4 and sum(1 for m in L if m is not l for t in m if t[1] > o[3] and min(t[2], b) - max(t[0], a) > th * 3 and (t[2] <= x0 or t[0] >= x1)) >= 2:
                l.remove(o); L.append([o]); break
    B = [[min(t[0] for t in l), min(t[1] for t in l), max(t[2] for t in l), max(t[3] for t in l), sum(t[2] - t[0] for t in l)] for l in L]
    # Überlappende und in der Spalte untereinander liegende Blöcke zusammenfassen
    if B:
        A = np.array(B, dtype=np.int64); da = np.ones(len(A), bool); folge = list(range(len(A)))
        def paar(a, b):
            u = np.minimum(a[..., 2], b[..., 2]) - np.maximum(a[..., 0], b[..., 0]); v = np.minimum(a[..., 3], b[..., 3]) - np.maximum(a[..., 1], b[..., 1])
            ma, mi = np.maximum(a[..., 2] - a[..., 0], b[..., 2] - b[..., 0]), np.minimum(a[..., 2] - a[..., 0], b[..., 2] - b[..., 0]); l = b[..., 1] - a[..., 3]
            return ((u > 0) & (v > 0), (u > .8 * mi) & (l >= 0) & (l < th * 4.5) & ((np.abs(a[..., 0] - b[..., 0]) < th * 2.5) | (mi > .8 * ma)) | (u > .9 * mi) & (-th < l) & (l < th * 1.2))
        J, M = paar(A[:, None], A[None]); M |= J; np.fill_diagonal(M, False)
        def kopf(i, j):
            """Eine einzelne breite Zeile, unter der noch eine andere Spalte steht: Kopfzeile der ganzen Seite, gehört zu keiner."""
            a, b = A[i], A[j]
            if a[3] - a[1] > th * 1.7 or max(b[0] - a[0], a[2] - b[2]) < th * 4 or b[3] - b[1] < th * 5: return False
            c = da & (A[:, 1] > a[3]) & (A[:, 3] - A[:, 1] > th * 2.5) & (A[:, 2] - A[:, 0] > th * 8) & ((A[:, 2] <= b[0]) | (A[:, 0] >= b[2]))
            return bool((c & (np.minimum(A[:, 2], a[2]) - np.maximum(A[:, 0], a[0]) > th * 4)).any())
        def frei(i, j):
            """Nichts anderes liegt zwischen den beiden Blöcken."""
            a, b = A[i], A[j]; c = da.copy(); c[i] = c[j] = False
            return not (c & (np.minimum(A[:, 2], max(a[2], b[2])) > np.maximum(A[:, 0], min(a[0], b[0]))) & (np.minimum(A[:, 3], b[3]) > np.maximum(A[:, 1], a[1]))).any()
        while True:
            folge.sort(key=lambda i: A[i, 1]); o = np.array(folge)
            i, j = next(((i, j) for i in o[M[o].any(axis=1)] for j in o[M[i, o]] if J[i, j] or frei(i, j) and not kopf(i, j)), (None, None))
            if i is None: break
            a, b = A[i], A[j]; A[i] = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]), a[4] + b[4]); da[j] = False; folge.remove(j)
            for x, y, quer in ((A[i], A, False), (A, A[i], True)):
                k, m = paar(x, y); m = (m | k) & da
                if quer: J[:, i], M[:, i] = k, m
                else: J[i], M[i] = k, m
            M[i, i] = False; M[j] = False; M[:, j] = False
        B = A[folge].tolist()
    # Tabellen: schmale Blöcke auf gleicher Höhe nebeneinander gehören zusammen
    aend = True
    while aend:
        aend = False
        for i, a in enumerate(B):
            for j, b in enumerate(B):
                v = min(a[3], b[3]) - max(a[1], b[1])
                if i != j and 0 <= b[0] - a[2] < th * 6 and b[2] - b[0] < th * 9 and v > .6 * max(a[3] - a[1], b[3] - b[1]):
                    B[i] = [a[0], min(a[1], b[1]), b[2], max(a[3], b[3]), a[4] + b[4]]; del B[j]; aend = True; break
            if aend: break
    R = [(z, ruhig(z)) for z in Z]
    def still(b):
        l = [(z[2] - z[0], ok) for z, ok in R if b[0] <= z[0] and z[2] <= b[2] and b[1] <= z[1] and z[3] <= b[3]]
        return sum(w * v for w, v in l) > .52 * sum(w for w, _ in l)
    B = [b for b in B if b[4] > th * 5 and still(b)]
    # Lesereihenfolge: darüber vor darunter, linke Spalte vor rechter, außer etwas Breites liegt dazwischen
    def vor(a, b):
        if ub(a, b) > 0: return a[1] < b[1]
        return a[2] <= b[0] + 1 and not any(ub(a, c) > 0 and ub(b, c) > 0 and b[1] < c[1] < a[1] for c in B)
    R, rest = [], sorted(B, key=lambda b: (b[0], b[1]))
    while rest:
        k = next((b for b in rest if not any(c is not b and vor(c, b) for c in rest)), rest[0]); R.append(k); rest.remove(k)
    # Wert: Länge der Zeilen in Blöcken, die wie Absätze aussehen (breit und mehrzeilig)
    return [tuple(b[:4]) for b in R], th, sum(b[4] for b in R if b[2] - b[0] > th * 8 and b[3] - b[1] > th * 2.5 and b[4] * th > .3 * (b[2] - b[0]) * (b[3] - b[1])), Z


def _zeilen(Z, th):
    """Stücke derselben gedruckten Zeile (Tabellen, weite Lücken) zusammenfassen, von oben nach unten."""
    aus = []
    for z in sorted(Z, key=lambda z: (z[1] + z[3]) / 2):
        a = aus[-1] if aus else None
        if a and min(a[3], z[3]) - max(a[1], z[1]) > .5 * min(a[3] - a[1], z[3] - z[1]):
            aus[-1] = (min(a[0], z[0]), min(a[1], z[1]), max(a[2], z[2]), max(a[3], z[3]), a[4] + z[4])
        else: aus.append(z)
    return aus


def untereinander(img, max_h=1500):
    """Alle Textblöcke der Seite ohne Fotos untereinander, als wenige Bilder; leer, wenn nichts gefunden wird."""
    return [m for m, _ in mit_zeilen(img, max_h)]


def mit_zeilen(img, max_h=1500):
    """Wie `untereinander`, dazu je Bild die gedruckten Zeilen: Kasten im Bild (x0,y0,x1,y1) und Länge in Zeilenhöhen."""
    from PIL import Image
    W, H = img.size
    k = min(1, 1200 / W)
    klein = np.asarray((img.resize((round(W * k), round(H * k)), Image.BILINEAR) if k < 1 else img).convert("RGB"), dtype=np.float32)
    B, th, _, Z = _beste((klein @ np.array([.3, .59, .11], np.float32)).astype(np.uint8))
    if not B: return []
    a, r = np.asarray(img.convert("RGB")), round(th / k * .5)
    f = min(2, max(1, 20 / (th / k)))             # kleine Schrift vergrößern
    st = [a[max(0, int(y0 / k) - r):int(y1 / k) + r, max(0, int(x0 / k) - r):int(x1 / k) + r] for x0, y0, x1, y1 in B]
    gruppen, h = [[]], 0
    for t in st:
        if gruppen[-1] and (h + t.shape[0]) * f > max_h: gruppen.append([]); h = 0
        gruppen[-1].append(t); h += t.shape[0] + r
    aus, nr = [], 0
    for l in gruppen:
        b = np.full((sum(t.shape[0] + r for t in l), max(t.shape[1] for t in l), 3), 255, np.uint8); y = 0
        zeilen = []
        for t in l:
            b[y:y + t.shape[0], :t.shape[1]] = t
            x0, y0, x1, y1 = B[nr]; nr += 1; dx, dy = max(0, int(x0 / k) - r), y - max(0, int(y0 / k) - r)
            for a0, b0, a1, b1, _ in _zeilen([z for z in Z if x0 <= z[0] and z[2] <= x1 and y0 <= z[1] and z[3] <= y1], th):
                zeilen.append(((a0 / k - dx) * f, (b0 / k + dy) * f, (a1 / k - dx) * f, (b1 / k + dy) * f, (a1 - a0) / max(th, (b1 - b0) * .8)))
            y += t.shape[0] + r
        m = Image.fromarray(b)
        aus.append((m.resize((round(m.width * f), round(m.height * f)), Image.BICUBIC) if f > 1 else m, zeilen))
    return aus


def textanteil(img):
    """Welcher Teil der Höhe besteht aus breiten Textzeilen? Absätze etwa 0,4 und mehr, Strickschriften und Fotos fast 0."""
    from PIL import Image
    k = min(1, 1200 / img.width)
    a = np.asarray((img.resize((round(img.width * k), round(img.height * k)), Image.BILINEAR) if k < 1 else img).convert("RGB"), dtype=np.float32)
    _, th, _, Z = _beste((a @ np.array([.3, .59, .11], np.float32)).astype(np.uint8))
    return sum(z[3] - z[1] for z in Z if z[2] - z[0] > th * 10 and z[3] - z[1] < th * 1.9) / a.shape[0]
