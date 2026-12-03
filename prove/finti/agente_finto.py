"""Agenti finti per prove/prova_coordina.py: nessun modello, nessuna rete.

Fanno a mano, con i comandi veri di verifica.py, quello che farebbero estrattore, verificatore e ricontrollore.
Comportamenti a richiesta, con variabili d'ambiente:
  FALSO_PROVE=sbaglia      il verificatore sbaglia la prova fissa P01
  FALSO_RICONTROLLO=cambia il ricontrollore cambia la classe delle prime due righe del campione
  FALSO_LIMITE=N           dopo N chiamate il verificatore fa metà lavoro e risponde con l'errore del limite d'uso
Ogni chiamata si scrive in FALSO_LOG (una riga JSON), se c'è."""
import json
import os
import re
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from verifica import leggi_jsonl as righe  # noqa: E402

LIMITE = "ERRORE_FINTO_LIMITE"
_conto = {"verificatore": 0}
_lock = threading.Lock()


def ruolo(system_prompt):
    testa = system_prompt[:400]
    if "ricontrollore" in testa:
        return "ricontrollore"
    if "spezzi soltanto" in system_prompt:
        return "estrattore"
    return "verificatore"


def campo(prompt, nome):
    """Il valore di una riga «NOME…: valore» del messaggio."""
    m = re.search(r"^%s[^:\n]*:\s*(.+)$" % re.escape(nome), prompt, re.M)
    return m.group(1).strip() if m else None


def verifica_py(cwd, env, *argomenti):
    """verifica.py con l'ambiente che coordina.py dà all'agente (VERIFICA_*), come lo lancerebbe un agente vero."""
    return subprocess.run([sys.executable, "-I", "verifica.py", *argomenti], cwd=cwd, env=env, capture_output=True, text=True)


def estrattore(prompt, cwd, env):
    unita = righe(os.path.join(cwd, campo(prompt, "UNITÀ")))
    lotto = campo(prompt, "LOTTO")
    with open(os.path.join(cwd, campo(prompt, "ELENCO da scrivere")), "w", encoding="utf-8") as f:
        for n, u in enumerate(unita, 1):
            testo = ("[%s] " % u["contesto"] if u.get("contesto") else "") + u["testo"]
            voce = {"id": "%s-%03d" % (lotto, n), "lotto": lotto, "unita": u["unita"], "file": u["file"],
                    "sezione": u["sezione"], "riga": u["riga"], "affermazione": testo}
            f.write(json.dumps(voce, ensure_ascii=False) + "\n")
    return "%d affermazioni su %d unità" % (len(unita), len(unita))


def ricontrollore(prompt, cwd, env):
    if os.environ.get("FALSO_RICONTROLLO") != "cambia":
        return "ricontrollate, nessuna cambiata"
    registro, corpus = campo(prompt, "REGISTRO"), campo(prompt, "CORPUS")
    for r in righe(os.path.join(cwd, campo(prompt, "CAMPIONE")))[:2]:
        nuova = dict(r, classe="NON VERIFICABILE", fonte="—", fonte_file="", citazione="", tentativi="ricontrollo finto",
                     nota_coordinatore="classe cambiata dal ricontrollore finto", metodo="coordinatore")
        verifica_py(cwd, env, "correggi", registro, "--corpus", corpus, "--motivo", "prova del ricontrollore finto",
                    "--riga", json.dumps(nuova, ensure_ascii=False))
    return "ricontrollate, due cambiate"


def verificatore(prompt, cwd, env):
    lotto = campo(prompt, "LOTTO")
    elenco = righe(os.path.join(cwd, campo(prompt, "ELENCO")))
    oltre_limite = False
    if os.environ.get("FALSO_LIMITE") and lotto != "PROVE":
        with _lock:
            _conto["verificatore"] += 1
            oltre_limite = _conto["verificatore"] > int(os.environ["FALSO_LIMITE"])
        if oltre_limite:
            elenco = elenco[:len(elenco) // 2]
    registro, corpus = campo(prompt, "REGISTRO"), campo(prompt, "CORPUS")
    for a in elenco:
        riga = {k: a.get(k) for k in ("id", "lotto", "file", "sezione", "riga", "affermazione")}
        riga.update(classe="VALUTAZIONE", fonte="—", fonte_file="", citazione="", tentativi="—", nota="", metodo="agente")
        if lotto == "PROVE" and os.environ.get("FALSO_PROVE") == "sbaglia" and a["id"] == "P01":
            riga.update(classe="NON VERIFICABILE", tentativi="risposta sbagliata di proposito")
        if "3.300" in a.get("affermazione", ""):  # l'errore messo nel progetto finto delle prove
            riga.update(classe="ERRATO", fonte="fonti/rata.md, riga 1", fonte_file="fonti/rata.md",
                        citazione="La rata è di 3.250 € al mese.", nota="la fonte dice 3.250 €")
        riga["classe_agente"] = riga["classe"]
        esito = verifica_py(cwd, env, "aggiungi", registro, "--corpus", corpus, "--riga", json.dumps(riga, ensure_ascii=False))
        if esito.returncode:
            return "riga rifiutata: " + esito.stdout + esito.stderr
    return LIMITE if oltre_limite else "fatte %d" % len(elenco)


def esegui(system_prompt, prompt, cwd, opzioni):
    chi = ruolo(system_prompt)
    if os.environ.get("FALSO_LOG"):
        with open(os.environ["FALSO_LOG"], "a", encoding="utf-8") as f:
            f.write(json.dumps({"agente": chi, "prompt": prompt[:300], "opzioni": opzioni,
                                "chiave_in_env": bool((opzioni.get("env") or {}).get("ANTHROPIC_API_KEY"))}, ensure_ascii=False) + "\n")
    env = dict(os.environ)
    env.update({k: v for k, v in (opzioni.get("env") or {}).items() if k.startswith("VERIFICA_")})
    return {"estrattore": estrattore, "ricontrollore": ricontrollore, "verificatore": verificatore}[chi](prompt, cwd, env)
