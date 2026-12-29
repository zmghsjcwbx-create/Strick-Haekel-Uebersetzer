FROM tailscale/tailscale:stable AS ts
FROM python:3.12-slim-bookworm
# Für den späteren Lesedienst schon dabei, damit er als normales Paket kommen kann
RUN pip install --no-cache-dir numpy pillow
COPY --from=ts /usr/local/bin/tailscale /usr/local/bin/tailscaled /usr/local/bin/
# Passt Tailscale nicht zu diesem Grundsystem, soll es schon beim Bauen auffallen
RUN tailscale version && tailscaled --version && (tailscaled --help 2>&1 || true) | grep -q outbound-http-proxy-listen
COPY verwalter.py /app/
COPY start /app/start
RUN chmod -R a+rX /app
ENV HOME=/tmp PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
CMD ["python","/app/verwalter.py"]
