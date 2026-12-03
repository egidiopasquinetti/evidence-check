#!/bin/bash
# installa.sh — prepara il motore di evidence-check nella cartella .venv qui accanto.
# Cerca un Python 3.10 o più recente; se c'è, crea .venv e ci installa claude-agent-sdk e pypdf (PDF senza poppler),
# alle versioni con cui lo strumento è stato usato (PACCHETTI qui sotto).
# Se non c'è, non installa niente: coordina.py userà `claude -p`, lo stesso motore. Non tocca niente fuori da qui.
# Uso: bash installa.sh controlla | esegui | verifica
set -u
QUI="$(cd "$(dirname "$0")" && pwd)"
MODO="${1:-controlla}"
PACCHETTI="claude-agent-sdk==0.2.176 pypdf==6.21.4"
trova() {
  for p in "${INSTALLA_PYTHON:-}" /opt/homebrew/bin/python3.13 /opt/homebrew/bin/python3.12 /opt/homebrew/bin/python3.11 \
           /opt/homebrew/bin/python3.10 /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
           "$(command -v python3.13 2>/dev/null)" "$(command -v python3.12 2>/dev/null)" "$(command -v python3.11 2>/dev/null)" \
           "$(command -v python3.10 2>/dev/null)" "$(command -v python3 2>/dev/null)"; do
    [ -n "$p" ] && [ -x "$p" ] && "$p" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null && { echo "$p"; return 0; }
  done
  return 1
}
PY="$(trova || true)"
CLI="$(command -v claude 2>/dev/null || ls "$HOME/.local/bin/claude" 2>/dev/null || true)"
case "$MODO" in
  controlla)
    echo "Python 3.10+: ${PY:-nessuno}"
    echo "comando claude: ${CLI:-nessuno}"
    [ -d "$QUI/.venv" ] && echo ".venv: c'è già" || echo ".venv: da creare"
    if [ -n "$PY" ]; then echo "esegui creerà .venv con $PY e installerà $PACCHETTI";
    elif [ -n "$CLI" ]; then echo "esegui non installerà niente: si userà claude -p";
    else echo "NON PRONTO: né Python 3.10+ né il comando claude"; exit 1; fi ;;
  esegui)
    if [ -z "$PY" ]; then echo "nessun Python 3.10+: niente da installare, motore claude -p (${CLI:-MANCA anche claude})"; [ -n "$CLI" ]; exit $?; fi
    [ -d "$QUI/.venv" ] || "$PY" -m venv "$QUI/.venv" || exit 1
    if [ "${INSTALLA_PROVA:-0}" = "1" ]; then echo "prova: pip saltato"; exit 0; fi
    "$QUI/.venv/bin/python" -m pip install --quiet $PACCHETTI || exit 1
    "$QUI/.venv/bin/python" -m pip freeze | grep -iE "claude-agent-sdk|pypdf" > "$QUI/.venv/VERSIONI.txt"
    echo "installato: $(tr '\n' ' ' < "$QUI/.venv/VERSIONI.txt")" ;;
  verifica)
    if [ -x "$QUI/.venv/bin/python" ]; then
      "$QUI/.venv/bin/python" -c 'import claude_agent_sdk, pypdf, sys; print("motore sdk pronto, Python %d.%d" % sys.version_info[:2])' || exit 1
    else
      [ -n "$CLI" ] && echo "motore claude -p: $CLI" || { echo "NON PRONTO"; exit 1; }
    fi ;;
  *) echo "uso: bash installa.sh controlla | esegui | verifica"; exit 2 ;;
esac
