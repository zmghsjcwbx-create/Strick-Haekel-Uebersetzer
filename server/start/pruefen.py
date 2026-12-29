"""Vorübergehender Reiter „Prüfen“. Lesen und Speichern liegen in lesen.py und ablage.py."""
from pathlib import Path


def einbauen(html):
    t = (Path(__file__).resolve().parent / "reiter.html").read_text("utf-8")
    for alt, neu in (("\n</nav>", '\n  <button type="button" role="tab" data-t="t" aria-selected="false">Prüfen</button>\n</nav>'),
                     ("</body>", t + "</body>")):      # erst am Ende, sonst klappt die Seite den Bereich zu
        if html.count(alt) != 1:
            raise RuntimeError(f"Der Reiter passt nicht mehr zur Webseite: {alt!r}")
        html = html.replace(alt, neu)
    return html
