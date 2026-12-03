#!/bin/bash
# avvia.sh — lancia coordina.py in background, con il Mac sveglio finché lavora (caffeinate), e torna subito.
# Uso: bash avvia.sh catena ordini/A.json ordini/B.json
#      bash avvia.sh esegui ordini/<ORDINE>.json
# Diario: lotti/corsa-<data ora>.log; avanzamento: ricevuta in ricevute/esiti e lotti/<LOTTO>/AVANZAMENTO.json.
set -u
QUI="$(cd "$(dirname "$0")" && pwd)"
cd "$QUI" || exit 1
PY="$QUI/.venv/bin/python"; [ -x "$PY" ] || PY=/usr/bin/python3
LOG="$QUI/lotti/corsa-$(date +%Y-%m-%d-%H%M).log"
mkdir -p "$QUI/lotti"
CAF=""; command -v caffeinate >/dev/null 2>&1 && CAF="caffeinate -i"
nohup $CAF "$PY" -B "$QUI/coordina.py" "$@" > "$LOG" 2>&1 &
echo "partito in background (processo $!), motore con $PY"
echo "diario: $LOG"
echo "per seguirlo: tail -f \"$LOG\""
