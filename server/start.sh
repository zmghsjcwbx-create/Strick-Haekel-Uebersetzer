#!/bin/bash
# Einmal auf dem Unraid ausführen:  bash start.sh
# Danach kommen neue Versionen über Tailscale, ohne Zugriff auf den Unraid.
set -euo pipefail
cd "$(dirname "$0")"
DATEN="${DATEN:-/mnt/user/appdata/strick-uebersetzer}"
NAME=strick-uebersetzer
[ -s schluessel ] || { echo "Die Datei „schluessel“ fehlt in diesem Ordner."; exit 1; }
echo "1/3 Baue (beim ersten Mal ein paar Minuten) ..."
docker build --pull -t "$NAME" .
mkdir -p "$DATEN"
install -m 400 schluessel "$DATEN/schluessel"
chown -R 99:100 "$DATEN"
echo "2/3 Starte ..."
docker rm -f "$NAME" >/dev/null 2>&1 || true
docker run -d --name "$NAME" --init --restart always --user 99:100 \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges \
  --memory 1g --pids-limit 300 --log-opt max-size=5m --log-opt max-file=2 \
  -v "$DATEN:/data" -e TS_NAME="${TS_NAME:-strick}" \
  -e OLLAMA="${OLLAMA:?Bitte OLLAMA=http://ADRESSE:11434 angeben}" -e LESE_PROXY=http://127.0.0.1:1055 "$NAME" >/dev/null
echo "3/3 Warte auf Tailscale (höchstens 10 Minuten) ..."
gezeigt=""
for _ in $(seq 300); do
  L="$(docker logs "$NAME" 2>&1 || true)"
  U="$(grep -o 'https://login\.tailscale\.com/[^ ]*' <<<"$L" | tail -1 || true)"
  if [ -n "$U" ] && [ "$U" != "$gezeigt" ]; then
    echo; echo "Bitte diese Adresse im Browser öffnen und anmelden:"; echo "  $U"; echo; gezeigt="$U"
  fi
  if grep -q 'Erreichbar: ' <<<"$L"; then
    echo "Fertig: $(grep -o 'Erreichbar: .*' <<<"$L" | tail -1 | cut -d' ' -f2)"
    echo "Jetzt noch in der Tailscale-Verwaltung beim Gerät „${TS_NAME:-strick}“ das Ablaufen der Anmeldung abschalten (Disable key expiry)."
    exit 0
  fi
  sleep 2
done
echo "Noch nicht verbunden. Letzte Meldungen:"; docker logs --tail 20 "$NAME"; exit 1
