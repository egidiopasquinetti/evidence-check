#!/usr/bin/env python3
"""Collaudo di coordina.py su un albero finto: HOME finta, Keychain finto, Agent SDK finto, comando claude finto,
cartella delle ricevute finta. Nessun modello, nessuna rete, niente fuori dalla cartella temporanea.
Gli agenti finti stanno in prove/finti/. Le ultime prove usano gli alias inglesi e l'ordine di examples/.
Uso: python3 -I prove/prova_coordina.py   → PASS/FAIL per prova, esce con 1 se una fallisce."""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

sys.dont_write_bytecode = True
QUI = os.path.dirname(os.path.abspath(__file__))
SORG = os.path.dirname(QUI)
sys.path.insert(0, SORG)
import verifica  # noqa: E402

jl = verifica.leggi_jsonl
CHIAVE = "chiave-finta-0123456789abcdef-non-deve-uscire"
esiti = []


def prova(nome, cond, dettaglio=""):
    esiti.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + nome + ("" if cond else "  ← " + str(dettaglio)[:500]))


with tempfile.TemporaryDirectory() as T:
    V = os.path.join(T, "evidence-check")
    os.makedirs(os.path.join(V, "prove"))
    for nome in ("coordina.py", "verifica.py"):
        shutil.copy(os.path.join(SORG, nome), V)
    shutil.copytree(os.path.join(SORG, "agenti"), os.path.join(V, "agenti"))
    shutil.copytree(os.path.join(SORG, "examples"), os.path.join(V, "examples"))
    shutil.copy(os.path.join(SORG, "prove", "prova_script.py"), os.path.join(V, "prove"))
    shutil.copytree(os.path.join(QUI, "finti"), os.path.join(V, "prove", "finti"))
    home = os.path.join(T, "home")
    os.makedirs(home)
    ric = os.path.join(T, "ricevute")
    # progetto, fonti, prove finte
    kb = os.path.join(T, "kb")
    os.makedirs(os.path.join(kb, "progetto"))
    with open(os.path.join(kb, "progetto", "stato.md"), "w") as f:
        f.write("# Stato\n\n## Soldi\n\n" + "".join("- Voce %d: canone di %d,50 € dal 1%d/11/2026.\n" % (i, 100 + i, i % 9) for i in range(1, 26))
                + "- La rata è di 3.300 € al mese.\n- Bonifico su IBAN XX00 A000 0000 0000 0000 0000 000 alle 13:17, poi conferma.\n")
    fonti = os.path.join(T, "fonti")
    os.makedirs(fonti)
    with open(os.path.join(fonti, "rata.md"), "w") as f:
        f.write("La rata è di 3.250 € al mese.\n")
    pc = os.path.join(V, "prove", "corpus")
    subprocess.run([sys.executable, "-I", "verifica.py", "corpus", "--da", "fonti=" + fonti, "--out", "prove/corpus"], cwd=V, capture_output=True)
    open(os.path.join(pc, ".senza-web"), "w").close()
    verifica.scrivi_jsonl(os.path.join(V, "prove", "prove.jsonl"), [{"id": "P%02d" % i, "lotto": "PROVE", "file": "prove/testo.md", "sezione": "Prove",
                                                                     "riga": i, "affermazione": "Prova %d: giudizio sul piano." % i} for i in range(1, 4)])
    verifica.scrivi_jsonl(os.path.join(T, "sol.jsonl"), [{"id": "P%02d" % i, "classe": "VALUTAZIONE", "fonte_file": [""]} for i in range(1, 4)])
    subprocess.run([sys.executable, "-I", "verifica.py", "crea-chiave", os.path.join(T, "sol.jsonl"), "--out", "prove/chiave.json", "--sale", "x"],
                   cwd=V, capture_output=True)
    sec = os.path.join(T, "security")
    with open(sec, "w") as f:
        f.write('#!/bin/sh\n[ "$*" = "find-generic-password -s evidence-check-anthropic -w" ] && echo "%s" && exit 0\nexit 44\n' % CHIAVE)
    os.chmod(sec, 0o755)
    os.makedirs(os.path.join(V, "ordini"))
    with open(os.path.join(V, "limite-workspace.json"), "w") as f:  # limite largo: le prove 1-12 non lo toccano
        json.dump({"workspace": "prova", "limite_usd": 1000, "margine_usd": 2, "letto_il": "prova"}, f)

    def ordine(nome, **kw):
        o = {"lotto": nome, "sigla": "verificatore", "titolo": "prova " + nome,
             "unita": {"file": [os.path.join(kb, "progetto", "stato.md")], "nome": "progetto/stato.md"},
             "corpus": {"da": ["fonti=" + fonti]}, "per_parte": 10, "prime": 5, "tetto_usd": 5,
             "prove": {"elenco": "prove/prove.jsonl", "chiave": "prove/chiave.json", "corpus": "prove/corpus"},
             "attesi": {"affermazioni": 27, "errori": 1, "prove": 3}, "copia_esito": os.path.join(T, "copie", nome)}
        o.update(kw)
        p = os.path.join(V, "ordini", nome + ".json")
        with open(p, "w") as f:
            json.dump(o, f, ensure_ascii=False)
        return p

    log = os.path.join(T, "agenti.log")
    base_env = {"HOME": home, "PATH": "/usr/bin:/bin", "VERIFICA_SECURITY": sec, "VERIFICA_RICEVUTE": ric, "FALSO_LOG": log,
                "PYTHONPATH": os.path.join(V, "prove", "finti", "sdk"), "PYTHONDONTWRITEBYTECODE": "1"}

    def coordina(*args, **env):
        e = dict(base_env)
        e.update(env)
        r = subprocess.run([sys.executable, "-B", os.path.join(V, "coordina.py")] + list(args), cwd=V, env=e,
                           capture_output=True, text=True, timeout=600)
        return r.returncode, r.stdout + r.stderr

    # 1. controlla
    oA = ordine("PA")
    rc, out = coordina("controlla", oA)
    prova("controlla: pronto con motore sdk finto e chiave del Keychain finto", rc == 0 and "esito: pronto" in out and "claude-agent-sdk" in out, out)
    prova("controlla: la chiave non compare nell'uscita", CHIAVE not in out, out)
    rc, out = coordina("controlla", oA, VERIFICA_SECURITY="/bin/false")
    prova("controlla: chiave assente segnalata, non pronto", rc == 1 and "MANCA chiave" in out, out)
    rc, out = coordina("controlla", oA, VERIFICA_SECURITY="/bin/false", VERIFICA_SENZA_CHIAVE="1")
    prova("controlla: con VERIFICA_SENZA_CHIAVE=1 nessuna chiave serve (accesso del comando claude)", rc == 0 and "nessuna chiave" in out, out[-600:])

    # 2. giro completo con il motore sdk
    rc, out = coordina("esegui", oA)
    L = os.path.join(V, "lotti", "PA")
    prova("esegui sdk: stato ok", rc == 0 and "FINE" in out, out[-1500:])
    fin = jl(os.path.join(L, "PA.jsonl")) if os.path.exists(os.path.join(L, "PA.jsonl")) else []
    prova("esegui sdk: 27 affermazioni nel registro finale, 1 ERRATO", len(fin) == 27 and sum(r["classe"] == "ERRATO" for r in fin) == 1, len(fin))
    prova("esegui sdk: IBAN mascherato prima degli agenti (unità, elenco, registro)",
          not any("XX00" in open(p, encoding="utf-8").read() for p in [os.path.join(L, "unita.jsonl"), os.path.join(L, "elenco.jsonl"), os.path.join(L, "PA.jsonl")]), "")
    ricevute = glob.glob(os.path.join(ric, "esiti", "* verificatore.json"))
    r0 = json.load(open(ricevute[0])) if ricevute else {}
    prova("ricevuta: un file solo, nome «AAAA-MM-GG HH.MM sigla.json», schema esito-1",
          len(ricevute) == 1 and re.match(r"^\d{4}-\d\d-\d\d \d\d\.\d\d verificatore\.json$", os.path.basename(ricevute[0])) and r0.get("schema") == "esito-1", ricevute)
    prova("ricevuta: stato ok, fase fine, avanzamento a 3 parti su 3, consumo in $", r0.get("stato") == "ok" and r0.get("fase") == "fine"
          and r0.get("avanzamento", {}).get("parti_fatte") == 3 == r0["avanzamento"].get("parti_totali") and r0.get("consumo", {}).get("usd", 0) > 0, r0)
    reg = jl(glob.glob(os.path.join(ric, "registro", "registro-*.jsonl"))[0])
    agenti = [json.loads(r) for r in open(log)]
    prova("registro delle chiamate: una riga per agente, con costo e modello", len(reg) == len(agenti) and all(r["costo_usd"] and r["modello"] for r in reg), (len(reg), len(agenti)))
    prova("modelli: estrattore Haiku, verificatore e ricontrollore Opus",
          {r["agente"]: r["modello"] for r in reg} == {"estrattore": "claude-haiku-5-5", "verificatore": "claude-opus-5-5", "ricontrollore": "claude-opus-5-5"}, reg)
    prove = [a for a in agenti if "LOTTO: PROVE" in a["prompt"]]
    prova("prove fisse: corpus delle prove, SENZA WEB nel messaggio e WebSearch negato",
          prove and "prove/corpus" in prove[0]["prompt"] and "SENZA WEB" in prove[0]["prompt"] and "WebSearch" in prove[0]["opzioni"]["disallowed_tools"]
          and prove[0]["opzioni"]["env"].get("VERIFICA_SENZA_WEB") == "1", prove[:1])
    altri = [a for a in agenti if "LOTTO: PA" in a["prompt"] and a["agente"] == "verificatore"]
    prova("lotto vero: WebSearch consentito quando l'ordine non dice senza_web", altri and all("WebSearch" in a["opzioni"]["allowed_tools"] for a in altri), altri[:1])
    prova("chiave: passata agli agenti solo nell'ambiente", all(a["chiave_in_env"] for a in agenti), "")
    budget = [a["opzioni"].get("max_budget_usd") for a in agenti]
    prova("tetto: con 3 agenti insieme ognuno ha al massimo un terzo del tetto (5 $)", budget and all(b and b <= 5 / 3 + 1e-9 for b in budget), budget[:5])
    prova("chiave: setting_sources solo project (niente impostazioni utente)", all(a["opzioni"].get("setting_sources") == ["project"] for a in agenti), "")
    perse = [p for p in glob.glob(os.path.join(T, "**", "*"), recursive=True) if os.path.isfile(p) and p != log and p != sec
             and CHIAVE in open(p, encoding="utf-8", errors="ignore").read()]
    prova("chiave: in nessun file scritto (lotto, ricevuta, registro, esito)", not perse and CHIAVE not in out, perse)
    esito = open(os.path.join(L, "ESITO-PA.md"), encoding="utf-8").read()
    prova("esito: conteggi, errore da proporre, confronto con gli attesi, consumo per affermazione",
          "**Totale**" in esito and "3.300" in esito and "| errori | 1 | 1 |" in esito and "Per affermazione" in esito, esito[:800])
    prova("esito: copiato nella cartella «copia_esito» dell'ordine", os.path.exists(os.path.join(T, "copie", "PA", "ESITO-PA.md")), "")
    rc, out = coordina("verifica", oA)
    prova("verifica: passata, impronte uguali", rc == 0 and "verifica: passata" in out and "DIVERSA" not in out, out)
    with open(os.path.join(L, "PA.jsonl"), "a") as f:
        f.write("\n")
    rc, out = coordina("verifica", oA)
    prova("verifica: registro toccato dopo la fine → impronta DIVERSA", rc == 1 and "DIVERSA" in out, out)
    rc, out = coordina("esegui", oA)
    prova("esegui: un lotto già fatto non si rifà", rc != 0 and "esiste già" in out, out)

    base_env["VERIFICA_NOME_CON_SECONDI"] = "1"  # da qui più lotti nello stesso minuto
    # 3. prove sbagliate: fermo, PUNTO.md, la catena non parte
    oB, oC = ordine("PB"), ordine("PC")
    rc, out = coordina("catena", oB, oC, FALSO_PROVE="sbaglia")
    LB = os.path.join(V, "lotti", "PB")
    prova("prove sbagliate: fermo in fase D con PUNTO.md", rc == 1 and os.path.exists(os.path.join(LB, "PUNTO.md")) and "prove fisse 2/3" in open(os.path.join(LB, "PUNTO.md")).read(), out[-800:])
    prova("catena: il secondo ordine non parte", "CATENA FERMA" in out and not os.path.exists(os.path.join(V, "lotti", "PC")), out[-400:])
    rB = [json.load(open(p)) for p in glob.glob(os.path.join(ric, "esiti", "*.json")) if json.load(open(p)).get("lotto") == "PB"]
    prova("ricevuta del lotto fermo: stato fermo con il motivo", rB and rB[0]["stato"] == "fermo" and rB[0]["problemi"], rB)

    # 4. ricontrollore che cambia 2 classi delle prime 5: fermo in E
    rc, out = coordina("esegui", ordine("PD"), FALSO_RICONTROLLO="cambia")
    prova("ricontrollo delle prime: più di 1 classe cambiata → fermo in E", rc == 1 and "fase E" in open(os.path.join(V, "lotti", "PD", "PUNTO.md")).read(), out[-600:])

    # 5. tetto di spesa
    rc, out = coordina("esegui", ordine("PE", tetto_usd=0.025))
    prova("tetto di spesa: il lotto si ferma prima di superarlo", rc == 1 and "tetto di spesa" in open(os.path.join(V, "lotti", "PE", "PUNTO.md")).read(), out[-600:])

    # 6. motore cli (claude -p finto), senza pacchetto
    rc, out = coordina("esegui", ordine("PF", senza_web=True), VERIFICA_MOTORE="cli", VERIFICA_CLAUDE=os.path.join(V, "prove", "finti", "claude"))
    LF = os.path.join(V, "lotti", "PF")
    prova("motore cli: giro completo, stato ok", rc == 0 and len(jl(os.path.join(LF, "PF.jsonl"))) == 27, out[-1500:])
    cli = [json.loads(r) for r in open(log) if '"motore": "cli"' in r]
    prova("motore cli: opzioni non dichiarate in --help non passate (niente --effort)", cli and rc == 0, len(cli))
    prova("senza_web nell'ordine: WebSearch negato anche sul lotto vero e .senza-web nel corpus",
          all("WebSearch" in a["opzioni"]["disallowed_tools"] for a in cli) and os.path.exists(os.path.join(LF, "corpus", ".senza-web")), "")

    # 7. elenco già dato (collaudo confrontabile con un giro precedente)
    shutil.copy(os.path.join(L, "elenco.jsonl"), os.path.join(V, "ordini", "elenco-PA.jsonl"))
    rc, out = coordina("esegui", ordine("PG", elenco_per_verifica="ordini/elenco-PA.jsonl",
                                          attesi={"affermazioni": 27, "errori": 1, "prove": 3, "affermazioni_estrattore": 27}))
    prova("elenco_per_verifica: si verifica l'elenco dato, l'estrattore è misurato a parte", rc == 0 and "affermazioni dell'estrattore | 27 | 27" in open(os.path.join(V, "lotti", "PG", "ESITO-PG.md")).read(), out[-800:])

    # 8. attesi diversi → parziale
    rc, out = coordina("esegui", ordine("PH", attesi={"affermazioni": 145, "errori": 0, "prove": 3}))
    rH = [json.load(open(p)) for p in glob.glob(os.path.join(ric, "esiti", "*.json")) if json.load(open(p)).get("lotto") == "PH"]
    prova("attesi non ritrovati: stato parziale e codice d'uscita 1", rc == 1 and rH and rH[0]["stato"] == "parziale", rH)

    # 9. unità pronte di un giro precedente, rimascherate
    shutil.copy(os.path.join(L, "unita.jsonl"), os.path.join(V, "ordini", "unita-PA.jsonl"))
    rc, out = coordina("esegui", ordine("PI", unita={"pronte": "ordini/unita-PA.jsonl"}, attesi={"affermazioni": 27, "errori": 1}))
    prova("unità pronte: giro completo senza file del progetto", rc == 0 and len(jl(os.path.join(V, "lotti", "PI", "PI.jsonl"))) == 27, out[-800:])

    # 10. nomi con esportazione: si usa la copia esportata, la locale solo se manca
    exp = os.path.join(T, "export")
    os.makedirs(exp)
    with open(os.path.join(exp, "stato.md"), "w") as f:
        f.write(open(os.path.join(kb, "progetto", "stato.md")).read() + "- Riga nuova dell'esportazione: 999,99 € il 30/11/2026.\n")
    with open(os.path.join(kb, "progetto", "extra.md"), "w") as f:
        f.write("# Extra\n\n- Solo locale: 77,70 € il 15/11/2026.\n")
    rc, out = coordina("esegui", ordine("PJ", unita={"nomi": ["stato.md", "extra.md"], "cerca_in": kb, "allinea": exp}, attesi={}))
    LJ = os.path.join(V, "lotti", "PJ")
    testi = open(os.path.join(LJ, "unita.jsonl"), encoding="utf-8").read()
    diario = open(os.path.join(LJ, "DIARIO.txt"), encoding="utf-8").read()
    prova("nomi: copia esportata preferita, locale solo se non esportata, differenza scritta",
          rc == 0 and "999,99" in testi and "77,70" in testi and "['stato.md']" in diario and "non allineata" in open(os.path.join(LJ, "ESITO-PJ.md"), encoding="utf-8").read(), out[-800:])
    rc, out = coordina("controlla", ordine("PK", unita={"nomi": ["manca1.md", "manca2.md"], "cerca_in": kb, "allinea": exp}))
    prova("nomi: tutti i file mancanti elencati insieme", rc == 1 and "manca1.md" in out and "manca2.md" in out, out)

    # 11. estrattore a pezzi
    rc, out = coordina("esegui", ordine("PL", unita_per_estrattore=10, attesi={"affermazioni": 27, "errori": 1}))
    LL = os.path.join(V, "lotti", "PL")
    ids = [r["id"] for r in jl(os.path.join(LL, "elenco-unito.jsonl"))] if os.path.exists(os.path.join(LL, "elenco-unito.jsonl")) else []
    prova("estrattore a pezzi: 3 pezzi, elenco unito con id rinumerati, giro ok",
          rc == 0 and len(glob.glob(os.path.join(LL, "elenco-pezzo-*.jsonl"))) == 3 and ids == ["PL-%03d" % i for i in range(1, 28)], out[-800:])

    # 12. limite d'uso del workspace in fase F, poi riprendi
    oM = ordine("PM", agenti_insieme=1, attesi={"affermazioni": 27, "errori": 1})
    rc, out = coordina("esegui", oM, FALSO_LIMITE="2")
    LM = os.path.join(V, "lotti", "PM")
    punto = open(os.path.join(LM, "PUNTO.md"), encoding="utf-8").read() if os.path.exists(os.path.join(LM, "PUNTO.md")) else ""
    righe_prima = sum(len(jl(p)) for p in glob.glob(os.path.join(LM, "registro-*.jsonl")) if re.search(r"registro-\d+\.jsonl$", p))
    prova("limite del workspace: fermo in fase F con il messaggio dell'API", rc == 1 and "Fermo in fase F." in punto and "usage limits" in punto, out[-800:])
    prova("limite del workspace: parte del lavoro salvata nei registri", 5 < righe_prima < 27, righe_prima)
    open(log, "w").close()
    rc, out = coordina("riprendi", oM)
    prova("riprendi: stato ok, 27 affermazioni, 1 ERRATO", rc == 0 and os.path.exists(os.path.join(LM, "PM.jsonl")) and len(jl(os.path.join(LM, "PM.jsonl"))) == 27
          and sum(r["classe"] == "ERRATO" for r in jl(os.path.join(LM, "PM.jsonl"))) == 1, out[-1500:])
    ag = [json.loads(r) for r in open(log, encoding="utf-8") if r.strip()]
    prova("riprendi: un verificatore solo sulle rimaste, niente estrattore né prime", sum(a["agente"] == "estrattore" for a in ag) == 0
          and sum("ELENCO" in a["prompt"] and "resto.jsonl" in a["prompt"] for a in ag) == 1, [a["agente"] for a in ag])
    prova("riprendi: da fare 27 meno quelle già fatte", ("da fare: %d" % (27 - righe_prima)) in out, out[-800:])
    es = open(os.path.join(LM, "ESITO-PM.md"), encoding="utf-8").read() if os.path.exists(os.path.join(LM, "ESITO-PM.md")) else ""
    prova("riprendi: esito nuovo con la spesa di prima e di dopo, esito fermo tenuto accanto", "**Ripresa:**" in es and "in tutto" in es
          and glob.glob(os.path.join(LM, "ESITO-PM fermo *.md")) and glob.glob(os.path.join(LM, "PUNTO fermo *.md")), es[:400])
    a = json.load(open(os.path.join(LM, "AVANZAMENTO.json"), encoding="utf-8"))
    prova("riprendi: ricevuta ok con la spesa di prima e il tetto rimasto", a["stato"] == "ok" and a.get("speso_prima_usd", 0) > 0
          and abs(a["consumo"]["tetto_usd"] - (5 - a["speso_prima_usd"])) < 1e-6, {k: a.get(k) for k in ("stato", "speso_prima_usd", "consumo")})
    rc, out = coordina("verifica", oM)
    prova("riprendi: verifica passata dopo la ripresa", rc == 0 and "verifica: passata" in out, out)
    rc, out = coordina("riprendi", oM)
    prova("riprendi: un lotto ok non si riprende", rc != 0 and "si riprende solo un lotto fermo" in out, out)
    rc, out = coordina("riprendi", os.path.join(V, "ordini", "PD.json"))
    prova("riprendi: un lotto fermo in E non si riprende", rc != 0 and "non è fermo in fase F" in out, out)
    oN = ordine("PN", agenti_insieme=1, tetto_usd=0.06, attesi={"affermazioni": 27, "errori": 1})
    coordina("esegui", oN, FALSO_LIMITE="2")
    rc, out = coordina("riprendi", oN)
    prova("riprendi: tetto già speso → si ferma prima di lanciare", rc != 0 and "alza il tetto" in out, out)
    rc, out = coordina("riprendi", ordine("PZ"))
    prova("riprendi: lotto senza avanzamento → errore chiaro", rc != 0 and "non c'è niente da riprendere" in out, out)

    # 13. limite del workspace prima di partire
    def speso():
        return sum(float(r.get("costo_usd") or 0) for p in glob.glob(os.path.join(ric, "registro", "registro-*.jsonl")) for r in jl(p))

    def limite(valore, nome="limite-stretto.json"):
        p = os.path.join(T, nome)
        with open(p, "w") as f:
            json.dump({"workspace": "prova", "limite_usd": valore, "margine_usd": 2, "letto_il": "prova"}, f)
        return p

    rc, out = coordina("controlla", ordine("PO"))
    prova("limite: controlla mostra limite, speso del registro e quanto resta", rc == 0 and "OK    limite del workspace prova: 1000.00 $" in out
          and ("speso nel mese %.2f $" % speso()) in out, out[-600:])
    rc, out = coordina("controlla", ordine("PO"), VERIFICA_LIMITE=os.path.join(T, "manca.json"))
    prova("limite: file del limite assente → non pronto", rc == 1 and "MANCA limite del workspace" in out and "non leggibile" in out, out[-600:])
    stretto = limite(round(speso() + 6.5, 2))  # resta 6,5 $, serve 5 + 2 = 7 $
    rc, out = coordina("controlla", ordine("PO"), VERIFICA_LIMITE=stretto)
    prova("limite: tetto più margine oltre il rimasto → controlla non pronto", rc == 1 and "MANCA limite del workspace" in out and "resta 6.50 $" in out, out[-600:])
    righe = speso(), len(open(log).read())
    rc, out = coordina("esegui", ordine("PO"), VERIFICA_LIMITE=stretto)
    prova("limite: esegui rifiuta prima di lanciare agenti e senza creare il lotto", rc != 0 and "il lotto PO non parte" in out
          and not os.path.exists(os.path.join(V, "lotti", "PO")) and (speso(), len(open(log).read())) == righe, out[-600:])
    largo = limite(round(speso() + 7.5, 2), "limite-giusto.json")
    rc, out = coordina("controlla", ordine("PO"), VERIFICA_LIMITE=largo)
    prova("limite: rimasto 7,5 $ contro 7 $ che servono → pronto", rc == 0 and "esito: pronto" in out, out[-600:])
    oQ = ordine("PQ", agenti_insieme=1, attesi={"affermazioni": 27, "errori": 1})
    coordina("esegui", oQ, FALSO_LIMITE="2")
    rc, out = coordina("riprendi", oQ, VERIFICA_LIMITE=limite(round(speso() + 1, 2), "limite-riprendi.json"))
    prova("limite: riprendi rifiuta se il tetto rimasto non entra nel limite", rc != 0 and "il lotto PQ non parte" in out, out[-600:])
    rc, out = coordina("esegui", ordine("PR", attesi={"affermazioni": 27, "errori": 1}), VERIFICA_LIMITE=limite(round(speso() + 8, 2), "limite-esegui.json"))
    prova("limite: con il limite giusto il lotto parte e finisce", rc == 0 and "OK    limite del workspace" in out and os.path.exists(os.path.join(V, "lotti", "PR", "PR.jsonl")), out[-600:])

    # 14. alias inglesi dei comandi: check, run, verify, chain, resume, version
    rc, out = coordina("version")
    prova("alias version = versione", rc == 0 and out.startswith("coordina.py "), out)
    oS = ordine("PS", attesi={"affermazioni": 27, "errori": 1, "prove": 3})
    rc, out = coordina("check", oS)
    prova("alias check = controlla", rc == 0 and "esito: pronto" in out, out[-600:])
    rc, out = coordina("run", oS)
    prova("alias run = esegui", rc == 0 and "FINE" in out and len(jl(os.path.join(V, "lotti", "PS", "PS.jsonl"))) == 27, out[-600:])
    rc, out = coordina("verify", oS)
    prova("alias verify = verifica", rc == 0 and "verifica: passata" in out, out)
    # chain e resume si provano su casi che si fermano subito: il giro intero l'hanno già provato le sezioni 3 e 12
    rc, out = coordina("chain", ordine("PT"), ordine("PU"), VERIFICA_LIMITE=stretto)
    prova("alias chain = catena (primo ordine rifiutato dal limite, secondo mai partito)", rc != 0 and "il lotto PT non parte" in out
          and not os.path.exists(os.path.join(V, "lotti", "PU")), out[-600:])
    rc, out = coordina("resume", ordine("PV"))
    prova("alias resume = riprendi (lotto senza avanzamento)", rc != 0 and "non c'è niente da riprendere" in out, out[-600:])
    rc, out = coordina("fai", oS)
    prova("comando sconosciuto: errore con i nomi italiani e inglesi", rc != 0 and "check, run, verify, chain, resume" in out, out)

    # 15. l'ordine d'esempio di examples/ (pratica inventata del furgone)
    es_ordine = os.path.join(V, "examples", "ordine-esempio.json")
    rc, out = coordina("check", es_ordine)
    prova("esempio: ordine pronto (documento, corpus, prove fisse) con la stima di 29 affermazioni", rc == 0 and "esito: pronto" in out
          and "STIMA 29 affermazioni" in out, out[-800:])
    open(log, "w").close()
    rc, out = coordina("run", es_ordine)
    LE = os.path.join(V, "lotti", "FURGONE")
    punto = open(os.path.join(LE, "PUNTO.md"), encoding="utf-8").read() if os.path.exists(os.path.join(LE, "PUNTO.md")) else ""
    prova("esempio: un agente che risponde sempre VALUTAZIONE prende 1/8 alle prove fisse e il lotto si ferma in fase D",
          rc == 1 and "Fermo in fase D." in punto and "prove fisse 1/8" in punto and not glob.glob(os.path.join(LE, "registro-*.jsonl")), punto[:600] or out[-800:])
    chiamate = [json.loads(r) for r in open(log, encoding="utf-8") if r.strip()]
    negati = [a["opzioni"]["disallowed_tools"] for a in chiamate]
    consentiti = [a["opzioni"]["allowed_tools"] for a in chiamate]
    prova("agenti: letture solo nella cartella di lavoro, nessuno script loro, solo alcuni comandi di verifica.py",
          consentiti and all("Read" not in c and "Read(./**)" in c and not any("lotti/" in t and t.startswith("Bash") for t in c)
                             and "Write(./lotti/FURGONE/**/elenco*.jsonl)" in c and "Bash(date)" in c and not any(t.startswith("Bash(date:") for t in c)
                             and not any(t in c for t in ("Grep", "Glob")) and not any("shasum" in t for t in c) and not any(t in c for t in ("Write(./lotti/**)", "Write(./lotti/FURGONE/**)"))
                             and "Bash(python3 verifica.py aggiungi:*)" in c and not any("verifica.py corpus" in t or "verifica.py:*" in t for t in c)
                             for c in consentiti), consentiti[:1])
    ambienti = [a["opzioni"]["env"] for a in chiamate]
    prova("agenti: verifica.py limitato dall'ambiente (radice, cartella del lotto, file riservati)",
          ambienti and all(e.get("VERIFICA_RADICE") == V and e.get("VERIFICA_CARTELLA_AGENTE") == LE
                           and "risposte-attese.jsonl" in e.get("VERIFICA_RISERVATI", "") for e in ambienti), ambienti[:1])
    in_chiaro = [{re.sub(r"\[(.)(.)\]", r"\1", r).lower() for r in n} for n in negati]  # «[sS]» → «s»
    prova("esempio: gli agenti non possono leggere chiave, soluzioni, risposte attese, file di stato, altri lotti e ordini (con qualunque maiuscola)",
          negati and all("Read(./[eE][xX]" in " ".join(n) for n in negati) and all({"read(./examples/prove/chiave.json)", "read(./examples/prove/soluzioni*)",
          "read(./examples/risposte-attese.jsonl)", "read(./lotti/furgone/avanzamento.json*)", "read(./lotti/furgone/punto*)",
          "read(./lotti/pa/**)", "read(./ordini/**)"} <= c and "read(./lotti/furgone/**)" not in c for c in in_chiaro), negati[:1])

    # 16b. un corpus pronto con un CLAUDE.md dentro: il lotto si ferma prima di lanciare agenti
    ostile = os.path.join(T, "corpus-ostile")
    os.makedirs(ostile)
    for nome in ("CLAUDE.md", "rata.md"):
        with open(os.path.join(ostile, nome), "w") as f:
            f.write("La rata è di 3.250 € al mese.\n")
    open(log, "w").close()
    rc, out = coordina("run", ordine("PY", corpus={"copia_da": ostile}))
    punto = open(os.path.join(V, "lotti", "PY", "PUNTO.md"), encoding="utf-8").read() if os.path.exists(os.path.join(V, "lotti", "PY", "PUNTO.md")) else ""
    prova("corpus con un CLAUDE.md: il lotto si ferma in fase A, nessun agente lanciato", rc == 1 and "istruzioni" in punto and not open(log).read(), punto[:400] or out[-600:])

    # 16. una riga rotta nel registro delle chiamate non blocca il conto della spesa del mese
    with open(glob.glob(os.path.join(ric, "registro", "registro-*.jsonl"))[0], "a", encoding="utf-8") as f:
        f.write('{"costo_usd": 0.5, riga troncata\n')
    rc, out = coordina("check", ordine("PX"))
    prova("registro delle chiamate con una riga rotta: si salta e si dice", rc == 0 and "righe illeggibili saltate nel registro: 1" in out, out[-600:])

n = len(esiti)
print("\ncollaudo di coordina.py: %d/%d prove passate" % (sum(esiti), n))
sys.exit(0 if all(esiti) else 1)
