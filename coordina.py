#!/usr/bin/env python3
# evidence-check coordinator: phases A-G with Claude agents, fixed-test gates, spending caps, receipts and resume.
# The code and its messages are in Italian; GLOSSARY.md maps commands, phases, classes and fields to English.
"""coordina.py — il coordinatore di evidence-check.

Fa da script quello che altrimenti farebbe una persona con una sessione di Claude Code: le fasi A-G, la divisione
in parti, al massimo N agenti alla volta, i controlli fra una fase e l'altra, l'esito.
Gli agenti (estrattore Haiku, verificatore e ricontrollore Opus) girano sul motore dell'Agent SDK:
il pacchetto Python claude-agent-sdk se c'è, altrimenti `claude -p` con le stesse opzioni.
Consumano il credito API con la chiave letta dal Keychain di macOS (servizio in VERIFICA_CHIAVE_SERVIZIO,
predefinito evidence-check-anthropic): la chiave passa solo nell'ambiente degli agenti, non si stampa e non si scrive.
Con VERIFICA_SENZA_CHIAVE=1 non si legge nessuna chiave: gli agenti usano l'accesso del comando claude (la quota del piano).

Uso (un comando per volta; fra parentesi l'alias inglese):
  python3 coordina.py controlla (check)  <ORDINE>.json   non spende: file, chiave, motore, stima del consumo
  python3 coordina.py esegui    (run)    <ORDINE>.json   fa il lotto; ricevuta in ricevute/esiti dopo ogni parte
  python3 coordina.py verifica  (verify) <ORDINE>.json   rilegge il lotto finito e lo confronta con gli attesi
  python3 coordina.py catena    (chain)  A.json B.json … esegue A; parte B solo se A passa la verifica
  python3 coordina.py riprendi  (resume) <ORDINE>.json   finisce un lotto fermo in fase F: solo le affermazioni rimaste e la fase G

Limite del workspace: controlla, esegui, riprendi e ogni lotto di catena sommano la spesa del mese in
ricevute/registro/registro-AAAA-MM.jsonl e rifiutano un lotto se tetto + margine supera il limite meno lo speso.
Il limite si scrive in limite-workspace.json accanto a coordina.py (modello in limite-workspace.esempio.json),
con il valore letto sulla Console di Anthropic.

Solo libreria standard di Python 3.9+; claude-agent-sdk (Python 3.10+) è facoltativo.
"""
import concurrent.futures as _cf
import datetime as _dt
import glob
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import redirect_stdout
from typing import Optional

VERSIONE = "2.2"
QUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, QUI)
import verifica  # noqa: E402

ROMA: Optional[_dt.tzinfo] = None
try:
    from zoneinfo import ZoneInfo
    ROMA = ZoneInfo("Europe/Rome")
except Exception:  # pragma: no cover
    pass

HOME = os.path.expanduser("~")
RICEVUTE = os.environ.get("VERIFICA_RICEVUTE") or os.path.join(QUI, "ricevute")
SERVIZIO_CHIAVE = os.environ.get("VERIFICA_CHIAVE_SERVIZIO") or "evidence-check-anthropic"
SECURITY = os.environ.get("VERIFICA_SECURITY", "/usr/bin/security")
LIMITE = os.environ.get("VERIFICA_LIMITE") or os.path.join(QUI, "limite-workspace.json")
MODELLI = {"haiku": "claude-haiku-5-5", "opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}
# Oltre a questi, lancia_agente nega la lettura della chiave delle prove fisse, delle soluzioni accanto e dei file
# che l'ordine elenca in «riservati».
DENY = ["Bash(rm:*)", "Bash(mv:*)", "Bash(curl:*)", "Bash(wget:*)", "Bash(git:*)", "Bash(ssh:*)",
        "Edit(./verifica.py)", "Edit(./coordina.py)", "Edit(./agenti/**)", "Edit(./prove/**)", "Write(./prove/**)",
        "Write(./agenti/**)", "Edit(./examples/**)", "Write(./examples/**)", "Edit(./.claude/**)", "WebFetch",
        "Read(~/.claude/**)", "Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.config/**)", "Read(~/Library/**)"]
# Variabili d'ambiente che il motore «claude -p» riceve oltre a quelle di lancia_agente (FALSO_*: solo le prove).
AMBIENTE_CLI = ("HOME", "USER", "LOGNAME", "TMPDIR", "LANG", "LC_ALL", "LC_CTYPE", "TERM", "SHELL", "CLAUDE_CONFIG_DIR")
ALIAS = {"check": "controlla", "run": "esegui", "verify": "verifica", "chain": "catena", "resume": "riprendi", "version": "versione"}
# Gli agenti leggono solo nella cartella di lavoro, scrivono solo nella cartella del loro lotto (lancia_agente) e dalla
# shell lanciano solo i comandi di verifica.py che servono a loro: niente script loro (i conti con «verifica.py calcola»).
COMANDI_AGENTI = ("aggiungi", "correggi", "registro", "conta", "scarica", "calcola")
# Grep e Glob non sono nella lista: come Read, valgono solo nella cartella di lavoro (fuori chiederebbero un permesso, che
# senza una persona davanti è negato). «date» senza argomenti: «date -f» legge file.
ALLOW_BASE = (["Read(./**)", "Bash(date)"]
              + ["Bash(python3%s verifica.py %s:*)" % (i, c) for c in COMANDI_AGENTI for i in ("", " -I")])
# File di stato e di lavoro del coordinatore dentro il lotto: gli agenti non li leggono e non li scrivono.
STATO_LOTTO = ("AVANZAMENTO.json*", "PUNTO*", "IMPRONTE.txt", "DIARIO.txt", "ESITO-*", "elenco-unito.jsonl",
               "elenco-verificato.jsonl", "regole.txt")


def altri_lotti(o):
    """Le cartelle degli altri lotti: un lotto già passato ha nei registri le risposte giuste alle prove fisse."""
    radice = os.path.join(QUI, "lotti")
    if not os.path.isdir(radice):
        return []
    return [os.path.join("lotti", x, "**") for x in sorted(os.listdir(radice)) if x != o["lotto"] and os.path.isdir(os.path.join(radice, x))]


def regola_lettura(percorso):
    """Regola Read(...) che vale con qualunque maiuscola: sul disco del Mac SOLUZIONI e soluzioni sono lo stesso file."""
    p = "".join("[%s%s]" % (c.lower(), c.upper()) if c.isalpha() else c for c in os.path.normpath(percorso))
    return "Read(/%s)" % p if os.path.isabs(percorso) else "Read(./%s)" % p


# ------------------------------------------------------------------ utilità
def adesso():
    return _dt.datetime.now(ROMA) if ROMA else _dt.datetime.now()


def ora():
    return adesso().strftime("%d/%m/%Y %H.%M.%S")


def sha(p):
    return verifica.sha256_file(p)


def v(argv):
    """Esegue un comando di verifica.py e ne cattura l'uscita."""
    buf = io.StringIO()
    with redirect_stdout(buf):
        try:
            rc = verifica.main(list(argv)) or 0
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else 1
            print(e)
    return rc, buf.getvalue()


class Fermo(Exception):
    """Un controllo atteso non torna: il lotto si ferma con PUNTO.md."""


def leggi_ordine(percorso):
    with open(percorso, encoding="utf-8") as f:
        o = json.load(f)
    for campo in ("lotto", "sigla"):
        if not o.get(campo):
            raise SystemExit("ERRORE: l'ordine non ha «%s»" % campo)
    if not re.fullmatch(r"[A-Za-z0-9-]+", o["lotto"]):
        raise SystemExit("ERRORE: nome del lotto con caratteri non ammessi: %r" % o["lotto"])
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", o["sigla"]):
        raise SystemExit("ERRORE: sigla non valida per i nomi delle ricevute: %r" % o["sigla"])
    o.setdefault("agenti_insieme", 3)
    o.setdefault("per_parte", 70)
    o.setdefault("prime", 10)
    o.setdefault("tetto_usd", 20.0)
    o.setdefault("senza_web", False)
    o.setdefault("prove", {})
    o["prove"].setdefault("elenco", "examples/prove/prove.jsonl")
    o["prove"].setdefault("chiave", "examples/prove/chiave.json")
    o["prove"].setdefault("corpus", "examples/corpus")
    o["prove"].setdefault("fare", True)
    o.setdefault("stima", {"token_per_affermazione": 3400, "usd_per_affermazione": 0.03,
                           "fonte": "stima di partenza da un giro precedente, non una misura di questo lotto"})
    o["_percorso"] = os.path.abspath(percorso)
    return o


def cartella_lotto(o):
    return os.path.join(QUI, "lotti", o["lotto"])


def rel(p):
    return os.path.relpath(p, QUI)


# ------------------------------------------------------------------ chiave e motore
def leggi_chiave():
    """La chiave dal Keychain di macOS: None se manca. Non si stampa mai. Con VERIFICA_SENZA_CHIAVE=1, stringa vuota:
    gli agenti usano l'accesso del comando claude."""
    if os.environ.get("VERIFICA_SENZA_CHIAVE") == "1":
        return ""
    try:
        r = subprocess.run([SECURITY, "find-generic-password", "-s", SERVIZIO_CHIAVE, "-w"],
                           capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return None
    k = r.stdout.strip()
    return k if r.returncode == 0 and k else None


def motore():
    """'sdk' se claude_agent_sdk si importa, altrimenti 'cli' se c'è claude, altrimenti None."""
    scelta = os.environ.get("VERIFICA_MOTORE")
    if scelta in (None, "", "sdk"):
        try:
            import claude_agent_sdk  # noqa: F401
            return "sdk"
        except ImportError:
            if scelta == "sdk":
                return None
    cli = trova_cli()
    return "cli" if cli else None


def trova_cli():
    for c in (os.environ.get("VERIFICA_CLAUDE"), shutil.which("claude"), os.path.join(HOME, ".local", "bin", "claude"),
              os.path.join(HOME, ".claude", "local", "claude")):
        if c and os.path.isfile(c) and os.access(c, os.X_OK):
            return c
    return None


def definizione(nome):
    """Frontmatter e testo di agenti/<nome>.md."""
    with open(os.path.join(QUI, "agenti", nome + ".md"), encoding="utf-8") as f:
        testo = f.read()
    m = re.match(r"---\n(.*?)\n---\n(.*)", testo, re.S)
    meta = {}
    for riga in m.group(1).split("\n"):
        k, _, val = riga.partition(":")
        meta[k.strip()] = val.strip()
    return {"modello": MODELLI.get(meta.get("model", "opus"), meta.get("model")), "effort": meta.get("effort", "high"),
            "turni": int(meta.get("maxTurns", "60")), "tools": [t.strip() for t in meta.get("tools", "").split(",") if t.strip()],
            "testo": m.group(2)}


class Contabilita:
    def __init__(self):
        self.lock = threading.Lock()
        self.agenti = []
        self.prenotato = 0.0  # budget dato agli agenti ancora in corsa

    def prenota(self, o, compito):
        """Il budget di un agente: mai oltre il tetto, contando anche gli agenti ancora in corsa. Senza tetto_agente_usd
        ogni agente ha al massimo il tetto diviso per gli agenti che possono girare insieme."""
        with self.lock:
            tetto = float(o["tetto_usd"])
            resta = tetto - self.usd() - self.prenotato
            budget = min(resta, float(o.get("tetto_agente_usd") or tetto / max(1, int(o["agenti_insieme"]))))
            if budget < 0.01:
                raise Fermo("tetto di spesa raggiunto (%.2f $ spesi e %.2f $ riservati su %.2f $) prima di lanciare %s"
                            % (self.usd(), self.prenotato, tetto, compito))
            self.prenotato += budget
            return budget

    def libera(self, budget):
        with self.lock:
            self.prenotato -= budget

    def aggiungi(self, voce):
        with self.lock:
            self.agenti.append(voce)

    def usd(self):
        return sum(a.get("usd") or 0 for a in self.agenti)

    def token(self):
        t = {"ingresso": 0, "uscita": 0, "cache_lettura": 0, "cache_scrittura": 0}
        for a in self.agenti:
            u = a.get("usage") or {}
            t["ingresso"] += int(u.get("input_tokens") or 0)
            t["uscita"] += int(u.get("output_tokens") or 0)
            t["cache_lettura"] += int(u.get("cache_read_input_tokens") or 0)
            t["cache_scrittura"] += int(u.get("cache_creation_input_tokens") or 0)
        t["totale"] = sum(t.values())
        return t


def lancia_agente(o, nome, compito, messaggio, chiave, conti, senza_web=False):
    """Un agente, fino alla fine. Ritorna la voce di contabilità (con 'testo' della risposta finale)."""
    d = definizione(nome)
    lotto_rel = rel(cartella_lotto(o))
    # con Write gli agenti scrivono solo l'elenco (estrattore); i registri passano da verifica.py, il corpus da scarica
    allow = ALLOW_BASE + ["Write(./%s/**/elenco*.jsonl)" % lotto_rel, "Edit(./%s/**/elenco*.jsonl)" % lotto_rel]
    chiave_prove = o["prove"]["chiave"]
    riservati = ([chiave_prove, os.path.join(os.path.dirname(chiave_prove), "soluzioni*")] + list(o.get("riservati", []))
                 + [os.path.join(lotto_rel, s) for s in STATO_LOTTO] + altri_lotti(o)
                 + ["ordini/**", "ricevute/**", "lotti/corsa-*", "limite-workspace.json"])
    if any("," in r for r in riservati):  # il motore cli unisce le regole con le virgole
        raise Fermo("un percorso riservato contiene una virgola: %s" % [r for r in riservati if "," in r])
    deny = DENY + [regola_lettura(r) for r in riservati] + ["Edit(./%s/corpus/**)" % lotto_rel]
    web = ("WebSearch" in d["tools"]) and not senza_web and not o.get("senza_web")
    if web:
        allow.append("WebSearch")
    else:
        deny.append("WebSearch")
        messaggio = "SENZA WEB: in questo giro non si usa il web; si lavora solo sul corpus.\n" + messaggio
    budget = conti.prenota(o, compito)
    # verifica.py, lanciato dall'agente, legge solo sotto QUI, scrive solo nel lotto e non apre i file riservati
    env = {"ANTHROPIC_API_KEY": chiave, "VERIFICA_SENZA_WEB": "0" if web else "1",
           "PATH": os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", "/usr/bin:/bin"),
           "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "VERIFICA_RADICE": QUI, "VERIFICA_CARTELLA_AGENTE": cartella_lotto(o),
           "VERIFICA_RISERVATI": os.pathsep.join(r if os.path.isabs(r) else os.path.join(glob.escape(QUI), r) for r in riservati),
           "VERIFICA_DOMINI": ",".join(o.get("domini_web", [])), "VERIFICA_SCARICA_LOCALE": "0"}
    if not chiave:  # VERIFICA_SENZA_CHIAVE=1: l'agente usa l'accesso del comando claude
        env.pop("ANTHROPIC_API_KEY")
    inizio = time.time()
    voce = {"agente": nome, "compito": compito, "modello": d["modello"], "inizio": ora()}
    m = motore()
    try:
        if m == "sdk":
            ris = _con_sdk(d, messaggio, allow, deny, env, budget)
        elif m == "cli":
            ris = _con_cli(d, messaggio, allow, deny, env, budget)
        else:
            raise Fermo("nessun motore: né claude_agent_sdk né il comando claude")
    finally:
        conti.libera(budget)
    voce.update(ris)
    voce["motore"] = m
    voce["durata_s"] = round(time.time() - inizio)
    voce["fine"] = ora()
    conti.aggiungi(voce)
    registra_chiamata(o, voce)
    if voce.get("errore"):
        raise Fermo("%s: il motore ha dato errore: %s" % (compito, str(voce["errore"])[:300]))
    return voce


def _con_sdk(d, messaggio, allow, deny, env, budget):
    import asyncio
    from claude_agent_sdk import ClaudeAgentOptions, query
    kw = dict(system_prompt=d["testo"], model=d["modello"], allowed_tools=allow, disallowed_tools=deny,
              max_turns=d["turni"], cwd=QUI, env=env, setting_sources=["project"], max_budget_usd=budget)
    kw["effort"] = d["effort"]
    opzioni = None
    for togli in (None, "effort", "max_budget_usd"):  # versioni del pacchetto senza questi campi
        if togli:
            kw.pop(togli, None)
        try:
            opzioni = ClaudeAgentOptions(**kw)
            break
        except TypeError:
            continue
    if opzioni is None:
        return {"errore": "ClaudeAgentOptions non accetta le opzioni base"}
    out = {}

    async def gira():
        async for msg in query(prompt=messaggio, options=opzioni):
            if type(msg).__name__ == "ResultMessage":
                out["usd"] = getattr(msg, "total_cost_usd", None)
                out["usage"] = dict(getattr(msg, "usage", None) or {})
                out["turni"] = getattr(msg, "num_turns", None)
                out["sessione"] = getattr(msg, "session_id", None)
                out["testo"] = getattr(msg, "result", "") or ""
                if getattr(msg, "is_error", False):
                    out["errore"] = getattr(msg, "subtype", "errore") + ": " + (out["testo"] or "")[:200]
    async def con_limite():
        await asyncio.wait_for(gira(), 4 * 3600)

    try:
        asyncio.run(con_limite())
    except asyncio.TimeoutError:
        out["errore"] = "oltre 4 ore"
    except Exception as e:  # il motore non è partito o si è rotto
        out["errore"] = "%s: %s" % (type(e).__name__, e)
    return out


_AIUTO = {}


def opzioni_cli():
    """Le opzioni che il comando claude installato dichiara in --help (si usano solo quelle)."""
    if "testo" not in _AIUTO:
        try:
            r = subprocess.run([trova_cli(), "--help"], capture_output=True, text=True, timeout=60)
            _AIUTO["testo"] = r.stdout + r.stderr
        except (OSError, subprocess.TimeoutExpired):
            _AIUTO["testo"] = ""
    return _AIUTO["testo"]


def _con_cli(d, messaggio, allow, deny, env, budget):
    aiuto = opzioni_cli()
    cmd = [trova_cli(), "-p", messaggio, "--output-format", "json", "--model", d["modello"],
           "--system-prompt", d["testo"], "--max-turns", str(d["turni"]),
           "--allowedTools", ",".join(allow), "--disallowedTools", ",".join(deny)]
    if "--setting-sources" not in aiuto:  # senza, gli agenti caricherebbero impostazioni, hook e CLAUDE.md dell'utente
        return {"errore": "il comando claude installato non dichiara --setting-sources: agenti non lanciati"}
    cmd += ["--setting-sources", "project"]
    if "--max-budget-usd" in aiuto:
        cmd += ["--max-budget-usd", "%.2f" % budget]
    if "--effort" in aiuto:
        cmd += ["--effort", d["effort"]]
    piena = {k: x for k, x in os.environ.items() if k in AMBIENTE_CLI or k.startswith("FALSO_")}
    piena.update(env)
    try:
        r = subprocess.run(cmd, cwd=QUI, env=piena, capture_output=True, text=True, timeout=4 * 3600)
    except subprocess.TimeoutExpired:
        return {"errore": "oltre 4 ore"}
    try:
        j = json.loads(r.stdout.strip().split("\n")[-1])
    except (json.JSONDecodeError, IndexError):
        return {"errore": "uscita non leggibile (codice %d): %s" % (r.returncode, (r.stderr or r.stdout)[-300:])}
    out = {"usd": j.get("total_cost_usd"), "usage": j.get("usage") or {}, "turni": j.get("num_turns"),
           "sessione": j.get("session_id"), "testo": j.get("result", "") or ""}
    if j.get("is_error"):
        out["errore"] = "%s: %s" % (j.get("subtype", "errore"), out["testo"][:200])
    return out


def registra_chiamata(o, voce):
    """Una riga per agente in ricevute/registro/registro-AAAA-MM.jsonl."""
    cart = os.path.join(RICEVUTE, "registro")
    os.makedirs(cart, exist_ok=True)
    u = voce.get("usage") or {}
    riga = {"data": adesso().isoformat(timespec="seconds"), "origine": "evidence-check", "lotto": o["lotto"],
            "agente": voce["agente"], "compito": voce["compito"], "modello": voce["modello"], "motore": voce.get("motore"),
            "token_ingresso": u.get("input_tokens"), "token_uscita": u.get("output_tokens"),
            "token_cache_lettura": u.get("cache_read_input_tokens"), "token_cache_scrittura": u.get("cache_creation_input_tokens"),
            "costo_usd": voce.get("usd"), "durata_s": voce.get("durata_s"), "sessione": voce.get("sessione"),
            "errore": voce.get("errore")}
    with open(os.path.join(cart, "registro-%s.jsonl" % adesso().strftime("%Y-%m")), "a", encoding="utf-8") as f:
        f.write(json.dumps(riga, ensure_ascii=False) + "\n")


def speso_del_mese():
    """Somma di costo_usd nel registro del mese in corso (ora italiana), righe lette e righe illeggibili (saltate)."""
    p = os.path.join(RICEVUTE, "registro", "registro-%s.jsonl" % adesso().strftime("%Y-%m"))
    tot, n, rotte = 0.0, 0, 0
    if os.path.isfile(p):
        with open(p, encoding="utf-8") as f:
            for r in f:
                if r.strip():
                    try:
                        tot += float(json.loads(r).get("costo_usd") or 0)
                        n += 1
                    except (ValueError, AttributeError, TypeError):
                        rotte += 1
    return round(tot, 4), n, rotte, p


def margine_workspace(o):
    """(ok, testo): il lotto entra nel limite mensile del workspace? Legge limite-workspace.json e il registro."""
    try:
        with open(LIMITE, encoding="utf-8") as f:
            c = json.load(f)
        limite = float(c["limite_usd"])
    except (OSError, ValueError, KeyError, TypeError) as e:
        return False, "limite del workspace: %s non leggibile (%s); scrivilo con il valore della Console" % (LIMITE, type(e).__name__)
    margine = float(c.get("margine_usd", 2))
    speso, n, rotte, p = speso_del_mese()
    resta = limite - speso
    serve = float(o["tetto_usd"]) + margine
    testo = ("limite del workspace %s: %.2f $ (%s); speso nel mese %.2f $ (%d righe di %s); resta %.2f $; "
             "serve tetto %.2f $ + margine %.2f $ = %.2f $" % (c.get("workspace", "API"), limite, c.get("letto_il", "data non scritta"),
                                                             speso, n, os.path.basename(p), resta, float(o["tetto_usd"]), margine, serve))
    if rotte:
        testo += "; righe illeggibili saltate nel registro: %d" % rotte
    return serve <= resta, testo


def blocca_se_oltre_limite(o):
    ok, testo = margine_workspace(o)
    if not ok:
        raise SystemExit("ERRORE: il lotto %s non parte, " % o["lotto"] + testo)
    print("OK    " + testo, flush=True)


# ------------------------------------------------------------------ ricevuta
class Ricevuta:
    """Un file in ricevute/esiti, «AAAA-MM-GG HH.MM <sigla>.json», riscritto dopo ogni parte (schema esito-1)."""

    def __init__(self, o, conti):
        self.o, self.conti = o, conti
        cart = os.path.join(RICEVUTE, "esiti")
        os.makedirs(cart, exist_ok=True)
        formato = "%Y-%m-%d %H.%M.%S" if os.environ.get("VERIFICA_NOME_CON_SECONDI") == "1" else "%Y-%m-%d %H.%M"
        for _ in range(70):  # due corse nello stesso minuto: si aspetta il minuto dopo, il nome resta quello del controllo
            self.t0 = adesso()
            nome = "%s %s.json" % (self.t0.strftime(formato), o["sigla"])
            if not os.path.exists(os.path.join(cart, nome)):
                break
            time.sleep(1)
        else:
            raise SystemExit("ERRORE: la ricevuta %s esiste già: non si sovrascrive" % nome)
        self.percorso = os.path.join(cart, nome)
        self.dati = {"schema": "esito-1", "attivita": o["sigla"], "lotto": o["lotto"], "titolo": o.get("titolo", o["lotto"]),
                     "inizio": self.t0.astimezone(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "fine": None,
                     "durata_s": 0, "stato": "in corso", "fase": "A", "avanzamento": {}, "consumo": {},
                     "letto": [rel(o["_percorso"])], "scritto": [], "problemi": [], "nota": ""}
        self.scrivi()

    def aggiorna(self, **kw):
        self.dati.update(kw)
        self.scrivi()

    def scrivi(self):
        d = self.dati
        d["durata_s"] = int((adesso() - self.t0).total_seconds())
        d["consumo"] = {"usd": round(self.conti.usd(), 4), "token": self.conti.token(), "agenti": len(self.conti.agenti),
                        "tetto_usd": self.o["tetto_usd"]}
        tmp = self.percorso + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False)
        os.replace(tmp, self.percorso)
        avanzamento = os.path.join(cartella_lotto(self.o), "AVANZAMENTO.json")
        with open(avanzamento + ".tmp", "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(avanzamento + ".tmp", avanzamento)


# ------------------------------------------------------------------ fasi
def fase_a(o, L, log):
    log("A", "inizio %s" % ora())
    rc, out = subprocess_prova_script()
    if rc != 0:
        raise Fermo("prova dello script non passata:\n" + out[-800:])
    log("A", out.strip().split("\n")[-1])
    corpus = os.path.join(L, "corpus")
    c = o.get("corpus", {})
    if c.get("copia_da"):
        if not os.path.isdir(corpus):
            shutil.copytree(os.path.join(QUI, c["copia_da"]) if not os.path.isabs(c["copia_da"]) else c["copia_da"], corpus,
                            ignore=shutil.ignore_patterns("*.jsonl", "lavoro-*", ".senza-web"))
        log("A", "corpus copiato da %s: %d file" % (c["copia_da"], sum(len(f) for _, _, f in os.walk(corpus))))
    elif c.get("da"):
        rc, out = v(["corpus", "--da"] + c["da"] + ["--out", corpus])
        if rc:
            raise Fermo("corpus: " + out)
        log("A", out.strip())
    if o.get("senza_web"):
        open(os.path.join(corpus, ".senza-web"), "w").close()
    u = risolvi_file(o, log)
    unita = os.path.join(L, "unita.jsonl")
    if u.get("pronte"):
        # unità già fatte in un giro precedente: si rimascherano con la 2.0 e si ricalcolano i dati
        pronte, nm = [], 0
        for x in verifica.leggi_jsonl(u["pronte"] if os.path.isabs(u["pronte"]) else os.path.join(QUI, u["pronte"])):
            t, k = verifica.maschera(x["testo"])
            nm += k
            pronte.append(dict(x, testo=t, dati=[[d[0], d[1], d[2]] for d in verifica.dati_di(t)]))
        verifica.scrivi_jsonl(unita, pronte)
        log("A", "unità pronte da %s: %d, dati mascherati %d" % (u["pronte"], len(pronte), nm))
    else:
        argv = ["unita"] + u["file"] + ["--lotto", o["lotto"], "--out", unita]
        for k in ("righe", "nome", "base"):
            if u.get(k):
                argv += ["--" + k, u[k]]
        rc, out = v(argv)
        if rc:
            raise Fermo("unita: " + out)
        log("A", out.strip())
    if o.get("nuove_da_registri"):
        registri = sorted(set(sum((glob.glob(g) for g in o["nuove_da_registri"]), [])))
        if not registri:
            raise Fermo("nuove: nessun registro trovato con %s" % o["nuove_da_registri"])
        rc, out = v(["nuove", unita, "--registri"] + registri + ["--out", os.path.join(L, "unita-nuove.jsonl")])
        log("A", out.strip())
        unita = os.path.join(L, "unita-nuove.jsonl")
    if o.get("filtra"):
        rc, out = v(["filtra", unita, "--out", os.path.join(L, "unita-perimetro.jsonl")])
        log("A", out.strip())
        unita = os.path.join(L, "unita-perimetro.jsonl")
    rc, out = v(["regole"] + u["file"]) if u.get("file") else (0, "")
    with open(os.path.join(L, "regole.txt"), "w", encoding="utf-8") as f:
        f.write(out)
    log("A", "regole: %s" % (out.strip().split("\n")[-1] if out.strip() else "nessun avviso"))
    n = len(verifica.leggi_jsonl(unita))
    att = o.get("attesi", {}).get("unita")
    if att is not None and n != att:
        raise Fermo("unità: %d, attese %d" % (n, att))
    istruzioni = [os.path.join(b, x) for b, ds, fs in os.walk(corpus) for x in fs + ds if x.casefold() in verifica.NOMI_ISTRUZIONI]
    if istruzioni:  # Claude Code li leggerebbe come istruzioni del progetto
        raise Fermo("il corpus contiene file che Claude Code legge come istruzioni: %s" % [rel(x) for x in istruzioni[:5]])
    return corpus, unita


def risolvi_file(o, log=None):
    """unita.file (percorsi) oppure unita.nomi. Con unita.allinea (cartella di un'esportazione del progetto)
    si usa la copia esportata, che fa fede; la copia locale sotto unita.cerca_in solo per i file non
    esportati. Le copie locali diverse dall'esportazione si scrivono nel diario e nell'esito."""
    u = dict(o.get("unita", {}))
    if u.get("nomi"):
        trovati, mancano, diversi, solo_locali = [], [], [], []
        for nome in u["nomi"]:
            locali = [os.path.join(b, f) for b, _, fs in os.walk(u.get("cerca_in") or "/nonesiste") for f in fs if f == nome]
            locali = [x for x in locali if "/archivio/" not in x] or locali
            esportata = os.path.join(u["allinea"], nome) if u.get("allinea") else None
            if esportata and os.path.isfile(esportata):
                trovati.append(esportata)
                if len(locali) == 1 and sha(locali[0]) != sha(esportata):
                    diversi.append(nome)
            elif len(locali) == 1:
                trovati.append(locali[0])
                solo_locali.append(nome)
            else:
                mancano.append("«%s» (%d copie locali%s)" % (nome, len(locali), ", non esportato" if esportata else ""))
        if mancano:
            raise Fermo("file del lotto non trovati o ambigui: " + "; ".join(mancano))
        u["file"] = trovati
        o["_non_allineati"] = diversi
        if log:
            log("A", "file: %d dall'esportazione, %d solo locali %s; copie locali diverse dall'esportazione: %s"
                % (len(trovati) - len(solo_locali), len(solo_locali), solo_locali, diversi or "nessuna"))
        if diversi and solo_locali:
            o["regole_lotto"] = (o.get("regole_lotto") or "") + ("\nLa copia locale del progetto non è allineata all'esportazione (%s): "
                                 "ogni riga dei file %s, presi dalla copia locale, porta nella nota «copia locale non allineata»."
                                 % (", ".join(diversi), ", ".join(solo_locali)))
    return u


def subprocess_prova_script():
    r = subprocess.run([sys.executable, "-I", "-B", os.path.join(QUI, "prove", "prova_script.py")], capture_output=True, text=True)
    return r.returncode, r.stdout


def fase_b(o, L, unita, chiave, conti, log):
    """Elenco delle affermazioni. Oltre «unita_per_estrattore» unità (40) le unità si dividono in pezzi, un
    estrattore per pezzo, fino a «agenti_insieme» insieme; ogni pezzo si controlla e, se serve, si rifà una volta;
    poi i pezzi si uniscono con gli id rinumerati (in un collaudo 190 unità in un estrattore solo erano troppe)."""
    tutte = verifica.leggi_jsonl(unita)
    passo = int(o.get("unita_per_estrattore", 40))
    pezzi = [tutte[i:i + passo] for i in range(0, len(tutte), passo)] or [[]]
    esiti = {}

    def uno(k, pezzo):
        uk = os.path.join(L, "unita-pezzo-%02d.jsonl" % k) if len(pezzi) > 1 else unita
        if len(pezzi) > 1:
            verifica.scrivi_jsonl(uk, pezzo)
        lotto_k = o["lotto"] + ("P%02d" % k if len(pezzi) > 1 else "")
        out = ""
        for giro in (1, 2):
            ek = os.path.join(L, "elenco%s%s.jsonl" % ("-pezzo-%02d" % k if len(pezzi) > 1 else "", "" if giro == 1 else "-2"))
            msg = ("UNITÀ: %s\nELENCO da scrivere: %s\nLOTTO: %s\nLeggi le unità con Read (a pezzi se il file è lungo) e scrivi l'elenco con Write, tutto in un file."
                   % (rel(uk), rel(ek), lotto_k))
            if giro == 2:
                msg += "\nAl primo giro il controllo ha trovato questi problemi; rifai l'elenco intero:\n" + out[:4000]
            lancia_agente(o, "estrattore", "elenco%s%s" % (" pezzo %d" % k if len(pezzi) > 1 else "", "" if giro == 1 else ", seconda passata"),
                          msg, chiave, conti)
            rc, out = v(["elenco", ek, "--unita", uk]) if os.path.exists(ek) else (1, "elenco non scritto")
            if rc == 0:
                break
        esiti[k] = (ek, rc, out, len(pezzo))

    with _cf.ThreadPoolExecutor(max_workers=int(o["agenti_insieme"])) as ex:
        fut = [ex.submit(uno, k, p) for k, p in enumerate(pezzi, 1)]
        for f in fut:
            if f.exception():
                raise f.exception()
    righe, problemi = [], []
    for k in sorted(esiti):
        ek, rc, out, nu = esiti[k]
        log("B", ("pezzo %d: " % k if len(pezzi) > 1 else "") + out.strip().split("\n")[0])
        if rc:
            persi = int(re.search(r"dati persi: (\d+)", out).group(1)) if re.search(r"dati persi: (\d+)", out) else 999
            scoperte = int(re.search(r"unità scoperte: (\d+)", out).group(1)) if re.search(r"unità scoperte: (\d+)", out) else 999
            if scoperte or persi > max(2, nu // 20):
                raise Fermo("elenco%s non passa neanche alla seconda passata (scoperte %d, dati persi %d)" % (" del pezzo %d" % k if len(pezzi) > 1 else "", scoperte, persi))
            problemi.append(out)
        righe += verifica.leggi_jsonl(ek)
    elenco = os.path.join(L, "elenco-unito.jsonl" if len(pezzi) > 1 else os.path.basename(esiti[1][0]))
    elenco = os.path.join(L, elenco) if not os.path.isabs(elenco) else elenco
    if len(pezzi) > 1:
        for i, r in enumerate(righe, 1):
            r["id"] = "%s-%03d" % (o["lotto"], i)
            r["lotto"] = o["lotto"]
        verifica.scrivi_jsonl(elenco, righe)
        rc, out = v(["elenco", elenco, "--unita", unita])
        log("B", "unito: " + out.strip().split("\n")[0])
    if problemi:
        with open(os.path.join(L, "elenco-problemi.txt"), "w", encoding="utf-8") as f:
            f.write("\n\n".join(problemi))
        log("B", "elenco accettato con pochi dati persi (sotto il 5%% delle unità del pezzo): elenco-problemi.txt")
    return elenco


def fase_c(o, L, elenco, corpus, log):
    dafare = os.path.join(L, "da-fare.jsonl")
    rc, out = v(["controlla", elenco, "--corpus", corpus, "--residuo", dafare])
    if rc:
        raise Fermo("controlla: " + out)
    log("C", out.strip().split("\n")[-1])
    v(["dividi", dafare, "--base", os.path.join(L, "parte"), "--prime", str(o["prime"]), "--parti", "1"])
    return dafare


def messaggio_verifica(o, lotto, elenco, corpus, registro):
    m = "LOTTO: %s\nELENCO: %s\nCORPUS: %s\nREGISTRO: %s\n" % (lotto, rel(elenco), rel(corpus), rel(registro))
    if o.get("regole_lotto"):
        m += "Regole del lotto:\n" + o["regole_lotto"].strip() + "\n"
    return m


def fase_d(o, L, chiave, conti, log):
    p = o["prove"]
    if not p.get("fare"):
        log("D", "prove fisse non rifatte (ordine)")
        return None
    PL = os.path.join(L, "prove")
    os.makedirs(PL, exist_ok=True)
    elenco = os.path.join(PL, "elenco.jsonl")
    rc, out = v(["controlla", os.path.join(QUI, p["elenco"]), "--corpus", os.path.join(QUI, p["corpus"]), "--residuo", elenco])
    registro = os.path.join(PL, "registro.jsonl")
    lancia_agente(o, "verificatore", "prove fisse", messaggio_verifica(o, "PROVE", elenco, os.path.join(QUI, p["corpus"]), registro),
                  chiave, conti, senza_web=True)
    rc, out = v(["prove", registro, "--chiave", os.path.join(QUI, p["chiave"])])
    log("D", out.strip().split("\n")[0])
    m = re.search(r"(\d+)/(\d+)", out)
    giuste, tot = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
    if giuste != tot:
        raise Fermo("prove fisse %d/%d:\n%s" % (giuste, tot, out))
    return "%d/%d" % (giuste, tot)


def classi(percorso):
    return {r["id"]: r.get("classe") for r in verifica.leggi_jsonl(percorso)} if os.path.exists(percorso) else {}


def ricontrolla(o, L, registro, campione, corpus, compito, chiave, conti):
    prima = classi(registro)
    msg = ("LOTTO: %s\nCAMPIONE: %s\nREGISTRO: %s\nCORPUS: %s\n" % (o["lotto"], rel(campione), rel(registro), rel(corpus)))
    if o.get("regole_lotto"):
        msg += "Regole del lotto:\n" + o["regole_lotto"].strip() + "\n"
    lancia_agente(o, "ricontrollore", compito, msg, chiave, conti, senza_web=True)
    dopo = classi(registro)
    return [(i, prima[i], dopo.get(i)) for i in prima if dopo.get(i) != prima[i]]


def fase_e(o, L, corpus, chiave, conti, log):
    prime = os.path.join(L, "parte-prime.jsonl")
    reg = os.path.join(L, "registro-1.jsonl")
    lancia_agente(o, "verificatore", "prime %d" % o["prime"], messaggio_verifica(o, o["lotto"], prime, corpus, reg), chiave, conti)
    rc, out = v(["registro", reg, "--corpus", corpus])
    if rc:
        raise Fermo("registro delle prime righe con problemi di forma:\n" + out[-800:])
    cambiate = ricontrolla(o, L, reg, reg, corpus, "ricontrollo delle prime", chiave, conti)
    log("E", "prime %d: %d classi cambiate dal ricontrollore %s" % (len(classi(reg)), len(cambiate), cambiate))
    if len(cambiate) > o.get("max_cambiate_prime", 1):
        raise Fermo("prime righe: il ricontrollore ha cambiato %d classi (%s): il lotto si ferma" % (len(cambiate), cambiate))
    return cambiate


def fase_f(o, L, corpus, chiave, conti, ric, log, n_tot):
    dopo = os.path.join(L, "parte-dopo.jsonl")
    righe = verifica.leggi_jsonl(dopo) if os.path.exists(dopo) else []
    n_parti = max(1, -(-len(righe) // int(o["per_parte"]))) if righe else 0
    if n_parti:
        v(["dividi", dopo, "--base", os.path.join(L, "parte"), "--parti", str(n_parti)])
    parti = [os.path.join(L, "parte-%d.jsonl" % i) for i in range(1, n_parti + 1)]
    fatte = [0]
    lock = threading.Lock()

    def una(i, parte):
        reg = os.path.join(L, "registro-%d.jsonl" % (i + 1))
        lancia_agente(o, "verificatore", "parte %d di %d" % (i, n_parti), messaggio_verifica(o, o["lotto"], parte, corpus, reg), chiave, conti)
        with lock:
            fatte[0] += 1
            fatti = sum(len(classi(p)) for p in registri_parti(L))
            ric.aggiorna(fase="F", avanzamento={"parti_fatte": fatte[0], "parti_totali": n_parti,
                                               "affermazioni_fatte": fatti, "affermazioni_totali": n_tot})
            log("F", "parte %d finita (%d di %d)" % (i, fatte[0], n_parti))

    ric.aggiorna(fase="F", avanzamento={"parti_fatte": 0, "parti_totali": n_parti, "affermazioni_totali": n_tot,
                                        "affermazioni_fatte": len(classi(os.path.join(L, "registro-1.jsonl")))})
    errori = []
    with _cf.ThreadPoolExecutor(max_workers=int(o["agenti_insieme"])) as ex:
        fut = {ex.submit(una, i, p): i for i, p in enumerate(parti, 1)}
        for f in _cf.as_completed(fut):
            if f.exception():
                errori.append("parte %d: %s" % (fut[f], f.exception()))
    for e in errori:
        log("F", "errore: %s" % e[:300])
    if errori and any("tetto di spesa" in e for e in errori):
        raise Fermo("; ".join(errori))
    registri = registri_parti(L)
    resto = os.path.join(L, "resto.jsonl")
    v(["restano", os.path.join(L, "da-fare.jsonl"), "--registri"] + registri + ["--out", resto])
    if os.path.exists(resto) and verifica.leggi_jsonl(resto):
        n = len(registri) + 1
        log("F", "ripresa su %d affermazioni rimaste" % len(verifica.leggi_jsonl(resto)))
        lancia_agente(o, "verificatore", "ripresa", messaggio_verifica(o, o["lotto"], resto, corpus, os.path.join(L, "registro-%d.jsonl" % n)), chiave, conti)
    return errori


def fase_g(o, L, corpus, elenco, chiave, conti, log):
    dafare = os.path.join(L, "da-fare.jsonl")
    finale = os.path.join(L, o["lotto"] + ".jsonl")
    registri = registri_parti(L)
    rc, out = v(["unisci"] + registri + ["--elenco", dafare, "--out", finale])
    log("G", out.strip().split("\n")[-1])
    if rc or not re.search(r"mancano 0\b", out) or not re.search(r"id fuori elenco: 0\b", out):
        raise Fermo("unisci: " + out[-800:])
    rc, out = v(["registro", finale, "--corpus", corpus])
    if rc:
        raise Fermo("registro finale con problemi:\n" + out[-800:])
    campione = os.path.join(L, "campione.jsonl")
    seme = o.get("seme") or "%s-%s" % (adesso().strftime("%Y%m%d"), o["lotto"])
    v(["campione", finale, "--seme", seme, "--out", campione])
    n_c = len(verifica.leggi_jsonl(campione))
    cambiate = ricontrolla(o, L, finale, campione, corpus, "ricontrollo del campione", chiave, conti)
    log("G", "campione di %d righe: %d classi cambiate %s" % (n_c, len(cambiate), cambiate))
    rc, conta = v(["conta", finale])
    return finale, n_c, cambiate, conta


def numeri(conta_out):
    """Dall'uscita di «verifica.py conta»: riga **Totale** e riga del tasso d'errore."""
    tot = re.search(r"\|\s*\*\*Totale\*\*\s*\|\s*([\d.]+)", conta_out)
    err = re.search(r"verificabili = ([\d.]+) / ([\d.]+)", conta_out)
    n = lambda x: int(x.replace(".", ""))
    return {"affermazioni": n(tot.group(1)) if tot else None,
            "errori": n(err.group(1)) if err else None, "verificabili": n(err.group(2)) if err else None}


def registri_parti(L):
    """registro-N.jsonl del lotto, in ordine di N (senza gli storici)."""
    trovati = [p for p in glob.glob(os.path.join(L, "registro-*.jsonl")) if re.fullmatch(r"registro-\d+\.jsonl", os.path.basename(p))]
    return sorted(trovati, key=lambda p: int(re.search(r"-(\d+)\.jsonl$", p).group(1)))


# ------------------------------------------------------------------ esito
def scrivi_esito(o, L, stato, info, conti, log_righe):
    p = os.path.join(L, "ESITO-%s.md" % o["lotto"])
    t = conti.token()
    righe = ["# Esito %s — %s" % (o["lotto"], o.get("titolo", "")), "",
             "Coordinatore: coordina.py %s, motore %s. Ordine: %s (sha256 %s…). Inizio %s, fine %s." % (
                 VERSIONE, motore(), rel(o["_percorso"]), sha(o["_percorso"])[:12], info.get("inizio"), ora()),
             "Stato: **%s**%s" % (stato, (" — " + info["motivo"]) if info.get("motivo") else ""), ""]
    if o.get("_non_allineati"):
        righe[3:3] = ["**Copia locale non allineata** all'esportazione per: %s. Le righe di questi file vanno lette con questa riserva." % ", ".join(o["_non_allineati"]), ""]
    if info.get("ripresa"):
        righe += ["**Ripresa:** " + info["ripresa"], ""]
    if info.get("conta"):
        righe += ["## Conteggi", "", "```", info["conta"].strip(), "```", ""]
    if info.get("errori_righe"):
        righe += ["## Errori da proporre al progetto", ""] + info["errori_righe"] + [""]
    if info.get("attesi"):
        righe += ["## Confronto con gli attesi dell'ordine", "", "| Voce | Atteso | Trovato |", "|---|---|---|"]
        righe += ["| %s | %s | %s |" % (k, a, b) for k, (a, b) in info["attesi"].items()] + [""]
    righe += ["## Fasi", ""] + ["- %s" % r for r in log_righe] + [""]
    righe += ["## Consumo", "", "| Agente | Compito | Modello | Token (ingresso/uscita/cache) | $ | Tempo |", "|---|---|---|---|---|---|"]
    for a in conti.agenti:
        u = a.get("usage") or {}
        righe.append("| %s | %s | %s | %s/%s/%s | %s | %s s |" % (
            a["agente"], a["compito"], a["modello"], u.get("input_tokens", "?"), u.get("output_tokens", "?"),
            (u.get("cache_read_input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0),
            ("%.4f" % a["usd"]) if a.get("usd") is not None else "?", a.get("durata_s")))
    n = info.get("n_affermazioni") or 0
    righe += ["", "Totale: %.2f $ riportati dal motore, %d token. Per affermazione: %s token e %s $ (stima dell'ordine: %s token, %s $; %s)." % (
        conti.usd(), t["totale"], (t["totale"] // n) if n else "—", ("%.4f" % (conti.usd() / n)) if n else "—",
        o["stima"]["token_per_affermazione"], o["stima"].get("usd_per_affermazione"), o["stima"].get("fonte")), ""]
    with open(p, "w", encoding="utf-8") as f:
        f.write("\n".join(righe))
    return p


def in_codice(testo, n=240):
    """Testo scritto da un agente dentro l'esito Markdown: fra apici inversi, così non diventa link né immagine."""
    return "`%s`" % re.sub(r"[`\r\n]", " ", str(testo or ""))[:n]


def righe_errori(finale):
    out = []
    for r in verifica.leggi_jsonl(finale):
        if r.get("classe") in ("ERRATO", "CALCOLO ERRATO", "SUPERATO"):
            out.append("- %s %s, riga %s — %s %s. Giusto: %s Fonte: %s" % (
                in_codice(r.get("id"), 60), in_codice(r.get("file"), 120), in_codice(r.get("riga"), 12), r["classe"],
                in_codice(r.get("affermazione"), 160), in_codice(r.get("nota")), in_codice(r.get("fonte"), 160)))
    return out


# ------------------------------------------------------------------ comandi
def controlla(o):
    print("coordina.py %s — controlla (non spende niente)" % VERSIONE)
    ok = True

    def riga(cond, testo):
        nonlocal ok
        ok = ok and cond
        print(("OK    " if cond else "MANCA ") + testo)

    m = motore()
    riga(m is not None, "motore: %s" % ({"sdk": "claude-agent-sdk (Python %d.%d)" % sys.version_info[:2], "cli": "claude -p (%s)" % trova_cli()}.get(m, "nessuno: né il pacchetto né il comando claude")))
    if os.environ.get("VERIFICA_SENZA_CHIAVE") == "1":
        riga(True, "nessuna chiave: gli agenti usano l'accesso del comando claude (VERIFICA_SENZA_CHIAVE=1)")
    else:
        riga(leggi_chiave() is not None, "chiave nel Keychain, servizio %s (letta e non stampata)" % SERVIZIO_CHIAVE)
    esistente = RICEVUTE
    while not os.path.isdir(esistente):
        esistente = os.path.dirname(esistente)
    riga(os.access(esistente, os.W_OK), "cartella delle ricevute: %s (scrivibile)" % RICEVUTE)
    riga(*margine_workspace(o))
    for nome in ("estrattore", "verificatore", "ricontrollore"):
        d = definizione(nome)
        riga(True, "agente %s: %s, sforzo %s, %d turni" % (nome, d["modello"], d["effort"], d["turni"]))
    if o.get("unita", {}).get("pronte"):
        pr = o["unita"]["pronte"]
        riga(os.path.isfile(pr if os.path.isabs(pr) else os.path.join(QUI, pr)), "unità pronte: %s" % pr)
    try:
        for f in risolvi_file(o).get("file", []):
            riga(os.path.isfile(f), "file del lotto: %s" % f)
    except Fermo as e:
        riga(False, str(e))
    c = o.get("corpus", {})
    for d in c.get("da", []):
        riga(os.path.exists(d.split("=", 1)[-1]), "fonte del corpus: %s" % d)
    if c.get("copia_da"):
        riga(os.path.isdir(os.path.join(QUI, c["copia_da"])), "corpus da copiare: %s" % c["copia_da"])
    for g in o.get("nuove_da_registri", []):
        riga(bool(glob.glob(g)), "registri precedenti: %s (%d)" % (g, len(glob.glob(g))))
    if o["prove"]["fare"]:
        riga(os.path.isfile(os.path.join(QUI, o["prove"]["chiave"])) and os.path.isdir(os.path.join(QUI, o["prove"]["corpus"])),
             "prove fisse con corpus proprio: %s" % o["prove"]["corpus"])
    riga(not os.path.exists(cartella_lotto(o)), "cartella del lotto nuova: lotti/%s" % o["lotto"])
    rc, out = subprocess_prova_script()
    riga(rc == 0, "prova dello script: %s" % out.strip().split("\n")[-1])
    n = o.get("attesi", {}).get("affermazioni") or o.get("stima", {}).get("affermazioni_previste")
    s = o["stima"]
    if n:
        print("STIMA %d affermazioni × %s token = %s token; × %s $ = %.2f $ (%s). Tetto dell'ordine: %.2f $."
              % (n, s["token_per_affermazione"], format(n * s["token_per_affermazione"], ",").replace(",", "."),
                 s.get("usd_per_affermazione"), n * float(s.get("usd_per_affermazione") or 0), s.get("fonte"), o["tetto_usd"]))
    print("esito: %s" % ("pronto" if ok else "non pronto"))
    return 0 if ok else 1


def esegui(o):
    L = cartella_lotto(o)
    if os.path.exists(os.path.join(L, "AVANZAMENTO.json")):
        raise SystemExit("ERRORE: lotti/%s esiste già con un avanzamento: per un giro nuovo usa un lotto nuovo" % o["lotto"])
    blocca_se_oltre_limite(o)
    os.makedirs(L, exist_ok=True)
    chiave = leggi_chiave()
    if chiave is None:
        raise SystemExit("ERRORE: chiave non trovata nel Keychain (servizio %s)" % SERVIZIO_CHIAVE)
    if motore() is None:
        raise SystemExit("ERRORE: nessun motore (installa claude-agent-sdk o il comando claude)")
    conti = Contabilita()
    ric = Ricevuta(o, conti)
    log_righe, info = [], {"inizio": ora()}

    def log(fase, testo):
        riga = "%s %s: %s" % (adesso().strftime("%H.%M.%S"), fase, testo)
        log_righe.append(riga)
        with open(os.path.join(L, "DIARIO.txt"), "a", encoding="utf-8") as f:
            f.write(riga + "\n")
        print(riga, flush=True)

    stato = "ok"
    try:
        ric.aggiorna(fase="A")
        corpus, unita = fase_a(o, L, log)
        ric.aggiorna(fase="B", avanzamento={"unita": len(verifica.leggi_jsonl(unita))})
        elenco = fase_b(o, L, unita, chiave, conti, log)
        elenco_estr = elenco
        if o.get("elenco_per_verifica"):
            log("B", "elenco dell'estrattore tenuto per il confronto; si verifica %s (ordine)" % o["elenco_per_verifica"])
            shutil.copy(os.path.join(QUI, o["elenco_per_verifica"]), os.path.join(L, "elenco-verificato.jsonl"))
            elenco = os.path.join(L, "elenco-verificato.jsonl")
        info["n_estrattore"] = len(verifica.leggi_jsonl(elenco_estr))
        ric.aggiorna(fase="C")
        dafare = fase_c(o, L, elenco, corpus, log)
        n_tot = len(verifica.leggi_jsonl(dafare))
        info["n_affermazioni"] = n_tot
        ric.aggiorna(fase="D", avanzamento={"affermazioni_totali": n_tot})
        info["prove"] = fase_d(o, L, chiave, conti, log)
        ric.aggiorna(fase="E")
        info["cambiate_prime"] = fase_e(o, L, corpus, chiave, conti, log)
        info["errori_parti"] = fase_f(o, L, corpus, chiave, conti, ric, log, n_tot)
        ric.aggiorna(fase="G")
        finale, n_c, camb, conta = fase_g(o, L, corpus, elenco, chiave, conti, log)
        info.update(conta=conta, errori_righe=righe_errori(finale), campione=n_c, cambiate_campione=camb)
        info["attesi"] = confronta_attesi(o, L, info)
        if any(a != b for a, b in info["attesi"].values()):
            stato = "parziale"
            info["motivo"] = "numeri diversi dagli attesi dell'ordine"
    except Fermo as e:
        stato = "fermo"
        info["motivo"] = str(e)
        with open(os.path.join(L, "PUNTO.md"), "w", encoding="utf-8") as f:
            f.write("# Punto del lotto %s (%s)\n\nFermo in fase %s.\n\n%s\n\nDiario in DIARIO.txt, avanzamento in AVANZAMENTO.json.\n"
                    % (o["lotto"], ora(), ric.dati.get("fase"), e))
        log(ric.dati.get("fase", "?"), "FERMO: %s" % str(e)[:400])
    except (Exception, SystemExit) as e:  # errore dello script (anche un JSONL rotto): si scrive e si esce
        stato = "fallito"
        info["motivo"] = "%s: %s" % (type(e).__name__, e)
        log(ric.dati.get("fase", "?"), "ERRORE DELLO SCRIPT: %s" % info["motivo"])
    return chiudi(o, L, stato, info, conti, ric, log_righe)



def chiudi(o, L, stato, info, conti, ric, log_righe):
    """Esito, impronte, copia dell'esito e ricevuta finale: uguale per esegui e riprendi."""
    esito = scrivi_esito(o, L, stato, info, conti, log_righe)
    impronte = {rel(p): sha(p) for p in [esito, os.path.join(L, o["lotto"] + ".jsonl")] if os.path.exists(p)}
    with open(os.path.join(L, "IMPRONTE.txt"), "w", encoding="utf-8") as f:
        f.write("".join("%s  %s\n" % (h, p) for p, h in impronte.items()))
    copia_esito(o, L)
    n = numeri(info.get("conta") or "")
    if n["affermazioni"] is None:
        nota = "%s: %s in fase %s, %.2f $ riportati dal motore" % (o["lotto"], stato, ric.dati.get("fase"), conti.usd())
    else:
            nota = ("%s: %s affermazioni, %s errori su %s verificabili, prove %s, %.2f $ riportati dal motore"
                % (o["lotto"], n["affermazioni"], n["errori"], n["verificabili"], info.get("prove") or "non rifatte", conti.usd()))
    ric.aggiorna(stato=stato, fase="fine", fine=_dt.datetime.now(_dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                 scritto=[rel(esito), "lotti/%s/%s.jsonl" % (o["lotto"], o["lotto"])],
                 problemi=[info["motivo"]] if info.get("motivo") else [], nota=nota)
    print("FINE %s — %s. Esito: %s" % (ora(), nota, esito))
    return 0 if stato == "ok" else 1



def _fermo(o, L, ric, log, e):
    with open(os.path.join(L, "PUNTO.md"), "w", encoding="utf-8") as f:
        f.write("# Punto del lotto %s (%s)\n\nFermo in fase %s.\n\n%s\n\nDiario in DIARIO.txt, avanzamento in AVANZAMENTO.json.\n"
                % (o["lotto"], ora(), ric.dati.get("fase"), e))
    log(ric.dati.get("fase", "?"), "FERMO: %s" % str(e)[:400])


def riprendi(o):
    """Finisce un lotto fermo in fase F (limite d'uso, errore del motore, interruzione) senza rifare il lavoro fatto:
    verifica solo le affermazioni che mancano dai registri, poi fa la fase G. Il tetto vale per tutto il lotto:
    in questo giro resta il tetto dell'ordine meno quello che il lotto ha già speso."""
    L = cartella_lotto(o)
    p = os.path.join(L, "AVANZAMENTO.json")
    if not os.path.exists(p):
        raise SystemExit("ERRORE: lotti/%s non ha un avanzamento: non c'è niente da riprendere" % o["lotto"])
    with open(p, encoding="utf-8") as f:
        a = json.load(f)
    if a.get("stato") != "fermo":
        raise SystemExit("ERRORE: lotti/%s è «%s»: si riprende solo un lotto fermo" % (o["lotto"], a.get("stato")))
    punto = os.path.join(L, "PUNTO.md")
    testo = ""
    if os.path.exists(punto):
        with open(punto, encoding="utf-8") as f:
            testo = f.read()
    if "Fermo in fase F." not in testo:
        raise SystemExit("ERRORE: lotti/%s non è fermo in fase F: per le altre fasi si rifà il lotto con un nome nuovo" % o["lotto"])
    dafare, corpus = os.path.join(L, "da-fare.jsonl"), os.path.join(L, "corpus")
    if not (os.path.exists(dafare) and os.path.isdir(corpus)):
        raise SystemExit("ERRORE: lotti/%s non ha da-fare.jsonl o corpus/: non si può riprendere" % o["lotto"])
    chiave = leggi_chiave()
    if chiave is None:
        raise SystemExit("ERRORE: chiave non trovata nel Keychain (servizio %s)" % SERVIZIO_CHIAVE)
    if motore() is None:
        raise SystemExit("ERRORE: nessun motore (installa claude-agent-sdk o il comando claude)")
    speso_prima = max(0.0, float(a.get("speso_prima_usd") or 0) + float((a.get("consumo") or {}).get("usd") or 0))
    tetto_ordine = float(o["tetto_usd"])
    if tetto_ordine - speso_prima < 0.5:
        raise SystemExit("ERRORE: il lotto ha già speso %.2f $ su un tetto di %.2f $: alza il tetto nell'ordine per riprenderlo"
                         % (speso_prima, tetto_ordine))
    o = dict(o, tetto_usd=round(tetto_ordine - speso_prima, 4))
    blocca_se_oltre_limite(o)
    momento = adesso().strftime("%Y-%m-%d %H.%M")
    for nome in ("ESITO-%s.md" % o["lotto"], "PUNTO.md"):
        if os.path.exists(os.path.join(L, nome)):  # si tengono: il nuovo esito prende il posto, il vecchio resta accanto
            os.replace(os.path.join(L, nome), os.path.join(L, nome[:-3] + " fermo " + momento + ".md"))
    conti = Contabilita()
    ric = Ricevuta(o, conti)
    ric.aggiorna(speso_prima_usd=round(speso_prima, 4), ripresa_di=a.get("inizio"), tetto_ordine_usd=tetto_ordine)
    log_righe, info = [], {"inizio": ora(), "n_affermazioni": len(verifica.leggi_jsonl(dafare))}

    def log(fase, testo):
        riga = "%s %s: %s" % (adesso().strftime("%H.%M.%S"), fase, testo)
        log_righe.append(riga)
        with open(os.path.join(L, "DIARIO.txt"), "a", encoding="utf-8") as f:
            f.write(riga + "\n")
        print(riga, flush=True)

    stato = "ok"
    try:
        ric.aggiorna(fase="F")
        log("F", "ripresa del lotto fermo (giro iniziato %s): %.2f $ già spesi, tetto rimasto %.2f $"
            % (a.get("inizio"), speso_prima, o["tetto_usd"]))
        resto = os.path.join(L, "resto.jsonl")
        registri = registri_parti(L)
        v(["restano", dafare, "--registri"] + registri + ["--out", resto])
        n_resto = len(verifica.leggi_jsonl(resto)) if os.path.exists(resto) else 0
        log("F", "affermazioni già nei registri: %d su %d; da fare: %d" % (info["n_affermazioni"] - n_resto, info["n_affermazioni"], n_resto))
        if n_resto:
            nuovo = os.path.join(L, "registro-%d.jsonl" % (len(registri) + 1))
            lancia_agente(o, "verificatore", "ripresa dopo il fermo", messaggio_verifica(o, o["lotto"], resto, corpus, nuovo), chiave, conti)
            v(["restano", dafare, "--registri"] + registri_parti(L) + ["--out", resto])
            rimaste = len(verifica.leggi_jsonl(resto)) if os.path.exists(resto) else 0
            if rimaste:
                raise Fermo("dopo la ripresa restano %d affermazioni senza riga nel registro" % rimaste)
            log("F", "ripresa finita: 0 affermazioni rimaste")
        ric.aggiorna(fase="G")
        finale, n_c, camb, conta = fase_g(o, L, corpus, dafare, chiave, conti, log)
        info.update(conta=conta, errori_righe=righe_errori(finale), campione=n_c, cambiate_campione=camb)
        info["attesi"] = confronta_attesi(o, L, info)
        if any(x != y for x, y in info["attesi"].values()):
            stato = "parziale"
            info["motivo"] = "numeri diversi dagli attesi dell'ordine"
    except Fermo as e:
        stato = "fermo"
        info["motivo"] = str(e)
        _fermo(o, L, ric, log, e)
    except (Exception, SystemExit) as e:  # errore dello script (anche un JSONL rotto): si scrive e si esce
        stato = "fallito"
        info["motivo"] = "%s: %s" % (type(e).__name__, e)
        log(ric.dati.get("fase", "?"), "ERRORE DELLO SCRIPT: %s" % info["motivo"])
    info["ripresa"] = ("lotto ripreso dopo un fermo in fase F (giro iniziato %s). Spesa del lotto: %.2f $ prima, %.2f $ in questa ripresa, "
                       "%.2f $ in tutto, su un tetto dell'ordine di %.2f $. L'esito del giro fermo è accanto, con «fermo» nel nome; "
                       "la tabella del consumo qui sotto è della sola ripresa." % (a.get("inizio"), speso_prima, conti.usd(),
                                                                                   speso_prima + conti.usd(), tetto_ordine))
    return chiudi(o, L, stato, info, conti, ric, log_righe)

def confronta_attesi(o, L, info):
    att = o.get("attesi", {})
    n = numeri(info.get("conta") or "")
    out = {}
    if "affermazioni" in att:
        out["affermazioni verificate"] = (att["affermazioni"], n["affermazioni"])
    if "errori" in att:
        out["errori"] = (att["errori"], n["errori"])
    if "prove" in att:
        out["prove fisse"] = ("%d/%d" % (att["prove"], att["prove"]), info.get("prove"))
    if "affermazioni_estrattore" in att:
        out["affermazioni dell'estrattore"] = (att["affermazioni_estrattore"], info.get("n_estrattore"))
    return out


def copia_esito(o, L):
    """Copia esito, impronte, diario e punto nella cartella «copia_esito» dell'ordine, se c'è."""
    dest = o.get("copia_esito")
    if not dest:
        return
    try:
        os.makedirs(dest, exist_ok=True)
        for nome in ("ESITO-%s.md" % o["lotto"], "IMPRONTE.txt", "DIARIO.txt", "PUNTO.md"):
            if os.path.exists(os.path.join(L, nome)):
                shutil.copy2(os.path.join(L, nome), os.path.join(dest, nome))
    except OSError as e:
        print("ATTENZIONE: copia dell'esito non riuscita: %s" % e)


def verifica_lotto(o):
    L = cartella_lotto(o)
    p = os.path.join(L, "AVANZAMENTO.json")
    if not os.path.exists(p):
        print("verifica: lotti/%s non ha un avanzamento" % o["lotto"])
        return 1
    with open(p, encoding="utf-8") as f:
        a = json.load(f)
    finale = os.path.join(L, o["lotto"] + ".jsonl")
    print("stato del giro: %s, fase %s" % (a.get("stato"), a.get("fase")))
    ok = a.get("stato") == "ok"
    if os.path.exists(finale):
        rc, out = v(["registro", finale, "--corpus", os.path.join(L, "corpus")])
        print(out.strip().split("\n")[-1])
        ok = ok and rc == 0
        rc, conta = v(["conta", finale])
        n = numeri(conta)
        att = o.get("attesi", {})
        for k in ("affermazioni", "errori"):
            if k in att:
                print("%s: attese %s, trovate %s" % (k, att[k], n[k]))
                ok = ok and att[k] == n[k]
    if os.path.exists(os.path.join(L, "IMPRONTE.txt")):
        with open(os.path.join(L, "IMPRONTE.txt"), encoding="utf-8") as f:
            impronte = [r.strip().split("  ", 1) for r in f if r.strip()]
        for h, pth in impronte:
            uguale = os.path.exists(os.path.join(QUI, pth)) and sha(os.path.join(QUI, pth)) == h
            print("impronta %s: %s" % (pth, "uguale" if uguale else "DIVERSA"))
            ok = ok and uguale
    print("verifica: %s" % ("passata" if ok else "NON passata"))
    return 0 if ok else 1


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    argv[0] = ALIAS.get(argv[0], argv[0])
    if argv[0] == "versione":
        print("coordina.py %s" % VERSIONE)
        return 0
    cmd, ordini = argv[0], [leggi_ordine(p) for p in argv[1:]]
    if not ordini:
        raise SystemExit("ERRORE: manca l'ordine")
    if cmd == "controlla":
        return max(controlla(o) for o in ordini)
    if cmd == "esegui":
        return esegui(ordini[0])
    if cmd == "verifica":
        return verifica_lotto(ordini[0])
    if cmd == "catena":
        for i, o in enumerate(ordini):
            rc = esegui(o)
            if rc != 0 or verifica_lotto(o) != 0:
                if i + 1 < len(ordini):
                    print("CATENA FERMA: %s non è passato; %s non parte" % (o["lotto"], ", ".join(x["lotto"] for x in ordini[i + 1:])))
                return 1
        return 0
    if cmd == "riprendi":
        return riprendi(ordini[0])
    raise SystemExit("ERRORE: comando sconosciuto %r (controlla, esegui, verifica, catena, riprendi; "
                     "in inglese check, run, verify, chain, resume)" % cmd)


if __name__ == "__main__":
    sys.exit(main())
