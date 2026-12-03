#!/usr/bin/env python3
# evidence-check deterministic part: units, claim lists, clues in the corpus, register rows, web pages, arithmetic.
# The code and its messages are in Italian; GLOSSARY.md maps commands, phases, classes and fields to English.
"""verifica.py — la parte deterministica di evidence-check: verifica affermazione per affermazione.

Prima lo script, poi gli agenti solo sul residuo. Solo libreria standard, Python 3.9+.

Comandi (ognuno ha --help):
  unita     spezza le righe di un file in unità (riga di tabella, voce di elenco, frase) con dati e avvisi
  regole    controlla le quattro regole di scrittura su un file (orari, articoli, bozze, «mancante»/«probabile»)
  corpus    copia in testo le fonti primarie in una cartella corpus/ con INDICE.tsv e impronte
  scarica   salva il testo di una pagina web nel corpus (web/), con data e ora italiana
  elenco    controlla l'elenco delle affermazioni scritto dall'estrattore (schema e copertura dei dati)
  controlla cerca i dati di ogni affermazione nel corpus: righe «trovate» al registro, il resto al residuo
  aggiungi  valida una riga di registro e la accoda (citazione controllata sul file del corpus)
  correggi  sostituisce una riga già scritta, validata come in aggiungi; la riga di prima va nello storico
  registro  controlla un registro intero (schema, classi, fonti, tentativi, citazioni)
  campione  sceglie le righe da ricontrollare (prime N, errori, non verificabili, quota dei corretti)
  conta     conteggi per classe e tasso d'errore di uno o più registri
  prove     corregge le risposte dell'agente alle prove fisse con la chiave in impronte
  confronta misura lo script contro un registro già ricontrollato (falsi «trovati»)
  restano   affermazioni dell'elenco non ancora nel registro (per ripartire dopo un'interruzione)
  filtra    perimetro «soldi e decisioni»: tiene le unità con importi, date o parole di decisione
  unisci    unisce i registri delle parti nell'ordine dell'elenco, senza doppioni
  dividi    spezza un elenco: le prime N per la prova sul lotto vero, il resto in parti per gli agenti
  nuove     tiene solo le unità che i registri di una verifica precedente non coprono già (dalla 2.0)
  calcola   fa un conto aritmetico (numeri, + - * / ** %, parentesi, round, abs, min, max) senza eseguire codice

Dalla 2.0: IBAN, numeri lunghi e telefoni mascherati già in `unita`; orari «13:17,» letti anche prima della
punteggiatura; `scarica` rifiuta di scaricare se il corpus ha il file .senza-web o se VERIFICA_SENZA_WEB=1.
"""
import argparse
import ast
import datetime as _dt
import fnmatch
import hashlib
import html.parser
import http.client
import ipaddress
import json
import operator
import os
import random
import re
import shutil
import socket
import subprocess
import sys
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from typing import Optional

ROMA: Optional[_dt.tzinfo] = None
try:
    from zoneinfo import ZoneInfo
    ROMA = ZoneInfo("Europe/Rome")
except Exception:  # pragma: no cover
    pass

VERSIONE = "2.0"

CLASSI = [
    "CORRETTO", "ERRATO", "CALCOLO CORRETTO", "CALCOLO ERRATO", "SUPERATO",
    "DATATO", "DETTO DAL TITOLARE", "NON VERIFICABILE", "VALUTAZIONE",
]
VERIFICABILI = ["CORRETTO", "DETTO DAL TITOLARE", "CALCOLO CORRETTO", "CALCOLO ERRATO", "SUPERATO", "ERRATO"]
ERRORI = ["ERRATO", "CALCOLO ERRATO"]
CON_FONTE = ["CORRETTO", "ERRATO", "CALCOLO CORRETTO", "CALCOLO ERRATO", "SUPERATO", "DATATO", "DETTO DAL TITOLARE"]
CAMPI_REGISTRO = ["id", "file", "sezione", "riga", "affermazione", "classe", "fonte", "tentativi", "nota"]
CAMPI_NUOVI = ["lotto", "fonte_file", "citazione", "metodo"]

MESI = {
    "gennaio": 1, "febbraio": 2, "marzo": 3, "aprile": 4, "maggio": 5, "giugno": 6, "luglio": 7,
    "agosto": 8, "settembre": 9, "ottobre": 10, "novembre": 11, "dicembre": 12,
    "gen": 1, "feb": 2, "mar": 3, "apr": 4, "mag": 5, "giu": 6, "lug": 7, "ago": 8, "set": 9,
    "ott": 10, "nov": 11, "dic": 12,
}
PAROLE_COMUNI = set("""
Il Lo La I Gli Le Un Una Uno Del Della Dei Delle Nel Nella Con Per Da Dal Dalla Su Sul Sulla Se Si
Non Ma Ed E O Anche Come Quando Dove Chi Che Cosa Oggi Ieri Prima Dopo Tutto Tutti Ogni Solo
Report Stato Tema Errore Correzione Da Fonte Nota Vedi Aperto Aperti Annunci Regole Scenari
DA VERIFICARE ALTA MEDIA STIMA BASSA Claude
""".split())

ORA_RE = re.compile(r"(?<![\d/])(?<!\d[.,])([01]?\d|2[0-3])[:.]([0-5]\d)(?![\d/%])(?![.,]\d)")
DATA_NUM_RE = re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?!\d)")
DATA_ISO_RE = re.compile(r"(?<!\d)(20\d\d)-(\d\d)-(\d\d)(?!\d)")
DATA_TESTO_RE = re.compile(r"(?<!\d)(\d{1,2})\s+(" + "|".join(sorted(MESI, key=len, reverse=True)) + r")\.?\s+(20\d\d)", re.I)
NUM_RE = re.compile(r"(?<![\w.,/])(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?|\d+\.\d+)(?![\w/])")
URL_RE = re.compile(r"\b((?:https?://)?(?:[a-z0-9-]+\.)+(?:com|it|eu|org|net|io|de|fr|gov\.it)(?:/[^\s)»,;]*)?)", re.I)
ART_RE = re.compile(r"\bart(?:icol[oi])?\.?\s*(\d+(?:\s*(?:bis|ter|quater))?)(?:\s*,?\s*(?:comma\s*\d+)?\s*(?:lett(?:era)?\.?\s*[a-z]\)?)?)?", re.I)
NORMA_RE = re.compile(r"\b(?:n\.|numero)\s*(\d{1,4})\b", re.I)
NOME_RE = re.compile(r"\b([A-Z][A-Za-zÀ-ÿ0-9&+\-]{2,}(?:\s+[A-Z][A-Za-zÀ-ÿ0-9&+\-]{1,})*)")
TARGA_RE = re.compile(r"\b([A-Z]{2}\d{3}[A-Z]{2})\b")


# ---------------------------------------------------------------- utilità
def ora_italiana():
    adesso = _dt.datetime.now(ROMA) if ROMA else _dt.datetime.now()
    return adesso.strftime("%d/%m/%Y %H.%M")


def sha256_file(percorso):
    h = hashlib.sha256()
    with open(percorso, "rb") as f:
        for blocco in iter(lambda: f.read(1 << 16), b""):
            h.update(blocco)
    return h.hexdigest()


def normalizza(testo):
    t = unicodedata.normalize("NFKC", testo).lower()
    t = t.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    t = t.replace("–", "-").replace("—", "-").replace(" ", " ")
    t = re.sub(r"[*_`|]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _vero(percorso):
    return os.path.realpath(os.path.abspath(percorso))


def _dentro(percorso, cartella):
    return (_vero(percorso) + os.sep).startswith(_vero(cartella) + os.sep)


def _confrontabile(percorso):
    """Senza maiuscole e con gli accenti in una forma sola: sul disco del Mac SOLUZIONI e soluzioni, «à» composta e
    scomposta sono lo stesso file."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", _vero(percorso)).casefold())


def riservato(percorso):
    """Vero se il file è fra quelli che coordina.py riserva a sé (VERIFICA_RISERVATI, modelli separati da os.pathsep)."""
    vero = _confrontabile(percorso)
    return any(fnmatch.fnmatchcase(vero, _confrontabile(m)) for m in os.environ.get("VERIFICA_RISERVATI", "").split(os.pathsep) if m)


def controlla_accesso(percorso, scrittura=False, nel_corpus=False):
    """Limiti per i comandi lanciati dagli agenti, attivi solo con le variabili che coordina.py mette nel loro ambiente:
    niente file riservati, niente letture fuori da VERIFICA_RADICE, scritture solo in VERIFICA_CARTELLA_AGENTE."""
    if riservato(percorso):
        raise SystemExit("RIFIUTATO: %s è riservato al coordinatore" % percorso)
    radice, cartella = os.environ.get("VERIFICA_RADICE"), os.environ.get("VERIFICA_CARTELLA_AGENTE")
    if radice and not _dentro(percorso, radice):
        raise SystemExit("RIFIUTATO: %s è fuori dalla cartella di lavoro" % percorso)
    if scrittura and cartella and not _dentro(percorso, cartella):
        raise SystemExit("RIFIUTATO: gli agenti scrivono solo nella cartella del lotto (%s)" % cartella)
    if scrittura and cartella and not nel_corpus and _dentro(percorso, os.path.join(cartella, "corpus")):
        raise SystemExit("RIFIUTATO: il corpus del lotto lo cambia solo «scarica»")


def controlla_registro(percorso):
    """Lanciati da un agente, aggiungi e correggi scrivono solo sui registri: registro*.jsonl o il registro finale del lotto."""
    cartella = os.environ.get("VERIFICA_CARTELLA_AGENTE")
    nome = os.path.basename(percorso)
    if cartella and not (re.fullmatch(r"registro(-\d+)?\.jsonl", nome) or nome == os.path.basename(os.path.normpath(cartella)) + ".jsonl"):
        raise SystemExit("RIFIUTATO: %s non è un registro" % percorso)
    controlla_accesso(percorso, scrittura=True)


def leggi_jsonl(percorso):
    controlla_accesso(percorso)
    righe = []
    with open(percorso, encoding="utf-8") as f:
        for n, riga in enumerate(f, 1):
            if riga.strip():
                try:
                    righe.append(json.loads(riga))
                except json.JSONDecodeError as e:
                    raise SystemExit("ERRORE %s riga %d: JSON non valido (%s)" % (percorso, n, e)) from None
    return righe


def scrivi_jsonl(percorso, righe):
    controlla_accesso(percorso, scrittura=True)
    os.makedirs(os.path.dirname(os.path.abspath(percorso)), exist_ok=True)
    with open(percorso, "w", encoding="utf-8") as f:
        for r in righe:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def intervallo(s):
    if not s:
        return None
    a, _, b = s.partition("-")
    return int(a), int(b or a)


# ------------------------------------------------------- estrazione dati
def valore_numero(s):
    """Numero in forma italiana → stringa canonica ('1.189'→'1189', '2,58'→'2.58')."""
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+(?:,\d+)?", s):
        s = s.replace(".", "").replace(",", ".")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        v = float(s)
    except ValueError:
        return None
    return ("%.6f" % v).rstrip("0").rstrip(".")


def valori_numero_corpus(s):
    """Nel corpus lo stesso letterale può essere italiano o inglese: tutte le letture."""
    out = set()
    v = valore_numero(s)
    if v:
        out.add(v)
    if re.fullmatch(r"\d+\.\d+", s):  # 2.152 inglese
        try:
            out.add(("%.6f" % float(s)).rstrip("0").rstrip("."))
        except ValueError:
            pass
    return out


def date_in(testo):
    out = []
    for m in DATA_ISO_RE.finditer(testo):
        out.append((int(m.group(3)), int(m.group(2)), int(m.group(1)), m.span()))
    for m in DATA_TESTO_RE.finditer(testo):
        out.append((int(m.group(1)), MESI[m.group(2).lower()], int(m.group(3)), m.span()))
    for m in DATA_NUM_RE.finditer(testo):
        g, me = int(m.group(1)), int(m.group(2))
        if not (1 <= g <= 31 and 1 <= me <= 12):
            continue
        a = m.group(3)
        anno = None
        if a:
            anno = int(a) + (2000 if len(a) == 2 else 0)
        out.append((g, me, anno, m.span()))
    return out


SEGNAPOSTO_RE = re.compile(r"\[(?:IBAN|numero|telefono) …\d{0,4}\]")


def dati_di(testo):
    """Dati confrontabili di un testo: [(tipo, chiave, forte)]. 'forte' = basta da solo a ancorare."""
    testo = SEGNAPOSTO_RE.sub(" ", testo)  # dalla 2.0: i segnaposto dei dati mascherati non sono dati
    dati, coperti = [], []

    def libero(span):
        return all(span[1] <= a or span[0] >= b for a, b in coperti)

    for g, me, anno, span in date_in(testo):
        coperti.append(span)
        chiave = "%02d/%02d" % (g, me) + ("/%d" % anno if anno else "")
        dati.append(("data", chiave, anno is not None))
    for m in ORA_RE.finditer(testo):
        if libero(m.span()):
            coperti.append(m.span())
            dati.append(("ora", "%02d:%s" % (int(m.group(1)), m.group(2)), False))
    for m in URL_RE.finditer(testo):
        coperti.append(m.span())
        dom = re.sub(r"^https?://", "", m.group(1).lower()).split("/")[0]
        dati.append(("sito", dom.replace("www.", ""), True))
    for m in TARGA_RE.finditer(testo):
        coperti.append(m.span())
        dati.append(("targa", m.group(1), True))
    for m in NUM_RE.finditer(testo):
        if not libero(m.span()):
            continue
        v = valore_numero(m.group(1))
        if v is None:
            continue
        coda = testo[m.end():m.end() + 4]
        unita = re.match(r"\s?(€|%|kw|km|l\b|mesi|anni|giorni)", coda, re.I)
        num = float(v)
        forte = ("." in v) or num >= 100 or bool(unita and num >= 10)
        if num < 3 and not unita and "." not in v:
            continue  # 1, 2: troppo comuni per contare
        dati.append(("numero", v, forte))
    for m in NOME_RE.finditer(testo):
        parola = m.group(1)
        if parola.split()[0] in PAROLE_COMUNI or parola.isdigit():
            continue
        if m.start() == 0 or testo[max(0, m.start() - 2):m.start()].strip() in (".", "|", "-", "*"):
            # a inizio frase o cella: conta solo se ha maiuscole interne o cifre (IVA, A4, X200)
            if not re.search(r"[A-Z].*[A-Z0-9]|\d", parola[1:]):
                continue
        dati.append(("nome", normalizza(parola), len(parola) >= 4))
    visti, unici = set(), []
    for d in dati:
        if (d[0], d[1]) not in visti:
            visti.add((d[0], d[1]))
            unici.append(d)
    return unici


IBAN_RE = re.compile(r"\b([A-Z]{2}\d{2})((?:\s?[A-Z0-9]){11,30})\b")
TEL_RE = re.compile(r"(?<![\w.,])(\+39[\s.]?)?((?:3\d{2}|0\d{1,3})[\s.]?\d{3,4}[\s.]?\d{3,4})(?![\w.,]\d)")
LUNGO_RE = re.compile(r"(?<![\w.,])(r?-?\d{9,})(?![\w]|[.,]\d)")
ID_RE = re.compile(r"(?i)\b((?:finanziament\w*|contratt\w*|pratic[ah]\w*|polizz\w*|codice|cod\.|numero|n\.|n°)\s*(?:n\.?\s*|n°\s*)?)(\d{6,8})(?![\w]|[.,]\d)")


def maschera(testo):
    """Dalla 2.0: IBAN, telefoni e numeri lunghi (conti, finanziamenti, polizze, id di bozze) diventano
    segnaposto con le ultime 4 cifre, prima che i dati arrivino a elenco, agenti e registro."""
    n = [0]

    def iban(m):
        corpo = re.sub(r"\s", "", m.group(2))
        if not re.search(r"\d{6,}", corpo):
            return m.group(0)
        n[0] += 1
        return "[IBAN …%s]" % corpo[-4:]

    def tel(m):
        cifre = re.sub(r"\D", "", m.group(2))
        if len(cifre) < 9 or len(cifre) > 11:
            return m.group(0)
        n[0] += 1
        return "[telefono …%s]" % cifre[-4:]

    def lungo(m):
        n[0] += 1
        return "[numero …%s]" % re.sub(r"\D", "", m.group(1))[-4:]

    t = IBAN_RE.sub(iban, testo)
    t = TEL_RE.sub(tel, t)
    t = LUNGO_RE.sub(lungo, t)

    def ident(m):
        n[0] += 1
        return m.group(1) + "[numero …%s]" % m.group(2)[-4:]

    t = ID_RE.sub(ident, t)
    return t, n[0]


def avvisi_regole(testo, file_ctx=""):
    """Le quattro regole di scrittura dei documenti da verificare."""
    avv = []
    low = testo.lower()
    if ORA_RE.search(testo) and re.search(r"mail|gmail|calendar|evento|utc|thread|bozza", low) \
            and not re.search(r"ora italiana|\bcet\b|\bcest\b", low):
        avv.append("ORARIO: orario di mail o calendario senza «ora italiana» (Gmail dà UTC)")
    if re.search(r"\butc\b", low) and not re.search(r"ora italiana", low):
        avv.append("ORARIO: orario in UTC, va scritto in ora italiana")
    if ART_RE.search(testo) and not re.search(r"«[^»]{8,}»", testo):
        avv.append("ARTICOLO: articolo citato senza il testo fra «» (citarlo dal documento)")
    if re.search(r"\bbozz[ae]\b", low) and re.search(r"\d{1,2}/\d{1,2}", testo) \
            and "ultima modifica" not in low:
        avv.append("BOZZA: data di una bozza Gmail non scritta come «ultima modifica del …»")
    if re.search(r"\bmancant[ei]\b|\bprobabil[ei]\b|\bprobabilmente\b|\bda confermare\b|\bnon trovat[oaie]\b|\bmanca\b", low) \
            and not re.search(r"cercat[oaie]|ricerca|provat[oaie]|tentativ", low):
        avv.append("MANCANTE: «mancante/probabile/da confermare» senza dove si è cercato")
    return avv


# ---------------------------------------------------------------- unità
MASCHERATI = [0]


def comando_unita(a):
    if len(a.file) > 1 and (a.righe or a.nome):
        raise SystemExit("ERRORE: con più file non si usano --righe né --nome (si prendono i file interi, col nome relativo a --base)")
    out, n = [], 0
    for percorso in a.file:
        nome = a.nome or (os.path.relpath(percorso, a.base) if a.base else percorso)
        n = _unita_file(percorso, nome, a, out, n)
    scrivi_jsonl(a.out, out)
    nd = sum(len(u["dati"]) for u in out)
    na = sum(1 for u in out if u["avvisi"])
    print("unità: %d da %d file; dati: %d; unità con avvisi di regola: %d; dati mascherati: %d → %s" % (len(out), len(a.file), nd, na, MASCHERATI[0], a.out))


def _unita_file(percorso, nome_file, a, out, n):
    with open(percorso, encoding="utf-8") as f:
        righe = f.read().split("\n")
    r0, r1 = intervallo(a.righe) or (1, len(righe))
    sezione = ""
    for i, riga in enumerate(righe, 1):
        if riga.startswith("#"):
            sezione = riga.lstrip("#").strip()
        if i < r0 or i > r1:
            continue
        t = riga.strip()
        if not t or t.startswith("#") or set(t) <= set("|-: ") or t == "---":
            continue
        pezzi = [c.strip() for c in t.strip("|").split("|")] if t.startswith("|") else [t.lstrip("-* ").strip()]
        if t.startswith("|") and i + 1 <= len(righe) and set(righe[i].strip()) <= set("|-: ") and righe[i].strip():
            continue  # riga d'intestazione della tabella
        contesto = ""
        if t.startswith("|") and len(pezzi) >= 2 and pezzi[0] and not dati_di(pezzi[0]) and len(pezzi[0]) <= 80:
            contesto = pezzi[0].strip("* ")  # la prima colonna è il tema della riga: contesto, non affermazione
            pezzi = [""] + pezzi[1:]
        for c, pezzo in enumerate(pezzi, 1):
            if not pezzo:
                continue
            pezzo, nm = maschera(pezzo)
            MASCHERATI[0] += nm
            n += 1
            out.append({
                "unita": "%s-U%03d" % (a.lotto, n), "lotto": a.lotto, "file": nome_file,
                "sezione": sezione, "riga": i, "cella": c, "contesto": contesto, "testo": pezzo,
                "dati": [[d[0], d[1], d[2]] for d in dati_di(pezzo)],
                "avvisi": avvisi_regole(pezzo),
            })
    return n


def comando_regole(a):
    tot = 0
    for percorso in a.file:
        with open(percorso, encoding="utf-8") as f:
            righe = f.read().split("\n")
        r0, r1 = intervallo(a.righe) or (1, len(righe))
        for i, riga in enumerate(righe, 1):
            if r0 <= i <= r1:
                for av in avvisi_regole(riga):
                    tot += 1
                    if not a.conta:
                        print("%s:%d: %s" % (os.path.basename(percorso), i, av))
    print("avvisi di regola: %d" % tot)
    return 1 if (tot and a.severo) else 0


# ---------------------------------------------------------------- corpus
class _Testo(html.parser.HTMLParser):
    def __init__(self):
        super().__init__()
        self.parti, self._salta = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"):
            self._salta += 1
        if tag in ("p", "br", "li", "tr", "h1", "h2", "h3", "h4", "div", "section", "td"):
            self.parti.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self._salta:
            self._salta -= 1

    def handle_data(self, data):
        if not self._salta:
            self.parti.append(data)


def html_a_testo(s):
    p = _Testo()
    p.feed(s)
    righe = [re.sub(r"[ \t]+", " ", r).strip() for r in "".join(p.parti).split("\n")]
    return "\n".join(r for r in righe if r)


def json_a_righe(obj, prefisso=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out += json_a_righe(v, "%s.%s" % (prefisso, k) if prefisso else str(k))
    elif isinstance(obj, list) and all(not isinstance(x, (dict, list)) for x in obj):
        out.append("%s = %s" % (prefisso, json.dumps(obj, ensure_ascii=False)))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += json_a_righe(v, "%s[%d]" % (prefisso, i))
    else:
        out.append("%s = %s" % (prefisso, json.dumps(obj, ensure_ascii=False)))
    return out


def testo_di(percorso):
    est = os.path.splitext(percorso)[1].lower()
    if est in (".md", ".txt", ".csv", ".tsv", ".py", ".eml", ".log", ".jsonl"):
        with open(percorso, encoding="utf-8", errors="replace") as f:
            return f.read(), None
    if est == ".json":
        with open(percorso, encoding="utf-8", errors="replace") as f:
            try:
                return "\n".join(json_a_righe(json.load(f))), None
            except json.JSONDecodeError:
                f.seek(0)
                return f.read(), None
    if est in (".html", ".htm"):
        with open(percorso, encoding="utf-8", errors="replace") as f:
            return html_a_testo(f.read()), None
    if est == ".pdf":
        if not shutil.which("pdftotext"):
            try:
                import pypdf  # facoltativo
                testo = "\n".join((pg.extract_text() or "") for pg in pypdf.PdfReader(percorso).pages)
                if len(testo.strip()) >= 50:
                    return testo, None
                return None, "PDF senza testo (scansione? serve OCR)"
            except ImportError:
                return None, "pdftotext assente (brew install poppler) e pypdf non installato: PDF non convertito"
            except Exception as e:  # PDF rotto
                return None, "PDF non leggibile: %s" % e
        r = subprocess.run(["pdftotext", "-layout", percorso, "-"], capture_output=True, text=True)
        if r.returncode != 0 or len(r.stdout.strip()) < 50:
            return None, "PDF senza testo (scansione? serve OCR)"
        return r.stdout, None
    try:  # un file con estensione sbagliata ma testo dentro (es. .docx che è markdown)
        with open(percorso, "rb") as f:
            grezzo = f.read()
        if b"\x00" not in grezzo[:4096]:
            return grezzo.decode("utf-8"), None
    except (UnicodeDecodeError, OSError):
        pass
    return None, "tipo non gestito (%s)" % est


def comando_corpus(a):
    radice = os.path.abspath(a.out)
    os.makedirs(radice, exist_ok=True)
    indice = os.path.join(radice, "INDICE.tsv")
    nuove, saltati = [], []
    escludi = [os.path.abspath(e) for e in (a.escludi or [])]
    for origine in a.da:
        etichetta, _, percorso = origine.partition("=")
        if not percorso:
            percorso, etichetta = etichetta, os.path.basename(os.path.normpath(etichetta))
        percorso = os.path.abspath(os.path.expanduser(percorso))
        file_lista = []
        if os.path.isfile(percorso):
            file_lista = [(percorso, os.path.basename(percorso))]
        else:
            for base, cartelle, files in os.walk(percorso):
                cartelle[:] = [c for c in cartelle if not c.startswith((".", "__"))]
                for nome in sorted(files):
                    p = os.path.join(base, nome)
                    file_lista.append((p, os.path.relpath(p, percorso)))
        for p, rel in file_lista:
            if any(p == e or p.startswith(e + os.sep) for e in escludi) or os.path.basename(p).startswith("."):
                continue
            testo, problema = testo_di(p)
            if testo is None:
                saltati.append((p, problema))
                continue
            dest_rel = os.path.join(etichetta, rel)
            if os.path.basename(dest_rel).casefold() in NOMI_ISTRUZIONI:  # Claude Code lo leggerebbe come istruzioni
                dest_rel += ".txt"
            if not dest_rel.endswith((".md", ".txt")):
                dest_rel += ".txt"
            dest = os.path.join(radice, dest_rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as f:
                f.write(testo)
            nuove.append([dest_rel, p, sha256_file(p), str(os.path.getsize(p)), str(testo.count("\n") + 1), ora_italiana()])
    esistenti = {}
    if os.path.exists(indice):
        with open(indice, encoding="utf-8") as f:
            for riga in f.read().splitlines()[1:]:
                c = riga.split("\t")
                if c and c[0]:
                    esistenti[c[0]] = c
    for c in nuove:
        esistenti[c[0]] = c
    with open(indice, "w", encoding="utf-8") as f:
        f.write("file_corpus\torigine\tsha256_origine\tbyte\trighe\tcopiato_il\n")
        for k in sorted(esistenti):
            f.write("\t".join(esistenti[k]) + "\n")
    print("corpus: %d file copiati in testo, %d saltati; INDICE.tsv con %d voci" % (len(nuove), len(saltati), len(esistenti)))
    for p, problema in saltati:
        print("  saltato: %s — %s" % (p, problema))


NOMI_ISTRUZIONI = ("claude.md", "claude.local.md", "agents.md", ".claude", ".mcp.json")
MAX_PAGINA = 20 * 1024 * 1024  # byte: oltre, scarica rifiuta la pagina


MAX_URL = 500  # caratteri: un indirizzo più lungo si rifiuta (limita quello che un agente può mettere in un URL)


class IndirizzoNonPubblico(OSError):
    pass


_PREFISSI_CON_IPV4 = [ipaddress.ip_network(n) for n in ("64:ff9b::/96", "64:ff9b:1::/48", "2002::/16", "::/96", "::ffff:0:0/96")]


def _pubblico(indirizzo):
    """Indirizzo pubblico, e non un indirizzo IPv6 che porta dentro un IPv4 (NAT64, 6to4, mappati)."""
    ip = ipaddress.ip_address(indirizzo.split("%")[0])
    return ip.is_global and not (ip.version == 6 and any(ip in rete for rete in _PREFISSI_CON_IPV4))


def _connetti_pubblico(conn):
    """Risolve il nome una volta, controlla che tutti gli indirizzi siano pubblici e si collega a uno di quelli:
    niente spazio fra controllo e connessione. VERIFICA_SCARICA_LOCALE=1 ammette gli indirizzi locali (solo prove)."""
    infos = socket.getaddrinfo(conn.host, conn.port, type=socket.SOCK_STREAM)
    if os.environ.get("VERIFICA_SCARICA_LOCALE") != "1" and not all(_pubblico(i[4][0]) for i in infos):
        raise IndirizzoNonPubblico("%s non è un indirizzo pubblico" % conn.host)
    ultimo = None
    for famiglia, tipo, proto, _, indirizzo in infos:  # tutti già controllati: si prova il primo che risponde
        sock = socket.socket(famiglia, tipo, proto)
        try:
            if isinstance(conn.timeout, (int, float)):
                sock.settimeout(conn.timeout)
            sock.connect(indirizzo)
            return sock
        except OSError as e:
            sock.close()
            ultimo = e
    raise ultimo or OSError("nessun indirizzo per %s" % conn.host)


class _HTTPPubblico(http.client.HTTPConnection):
    def connect(self):
        self.sock = _connetti_pubblico(self)


class _HTTPSPubblico(http.client.HTTPSConnection):
    def connect(self):
        self.sock = self._context.wrap_socket(_connetti_pubblico(self), server_hostname=self.host)


class _GestoreHTTP(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(_HTTPPubblico, req)


class _GestoreHTTPS(urllib.request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_HTTPSPubblico, req, context=self._context)


class _SoloHTTP(urllib.request.HTTPRedirectHandler):
    """Segue un reindirizzamento solo verso http o https; l'indirizzo lo ricontrolla la connessione."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not re.match(r"https?://", newurl, re.I) or not dominio_ammesso(newurl):
            raise urllib.error.URLError("reindirizzamento non ammesso: %s" % newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def dominio_ammesso(url):
    """Con VERIFICA_DOMINI (domini separati da virgole, dal campo «domini_web» dell'ordine) solo quei domini e i loro sottodomini."""
    ammessi = [d.strip().lower().lstrip(".") for d in os.environ.get("VERIFICA_DOMINI", "").split(",") if d.strip()]
    if not ammessi:  # un agente scarica solo dai domini dell'ordine; a mano, da qualunque indirizzo pubblico
        return not os.environ.get("VERIFICA_CARTELLA_AGENTE")
    host = (urllib.parse.urlsplit(url).hostname or "").lower()
    return any(host == d or host.endswith("." + d) for d in ammessi)


def comando_scarica(a):
    if not re.match(r"https?://", a.url, re.I) or len(a.url) > MAX_URL:
        print("RIFIUTATO: scarica accetta solo indirizzi http:// o https:// fino a %d caratteri" % MAX_URL)
        return 3
    if not dominio_ammesso(a.url):
        print("RIFIUTATO: %s non è fra i domini ammessi dall'ordine" % urllib.parse.urlsplit(a.url).hostname)
        return 3
    if os.environ.get("VERIFICA_SENZA_WEB") == "1" or os.path.exists(os.path.join(os.path.abspath(a.corpus), ".senza-web")):
        print("RIFIUTATO: in questo giro lo scarico dal web è spento (prove fisse o corpus chiuso). "
              "La riga resta sulle fonti del corpus: se non bastano, NON VERIFICABILE con il tentativo scritto.")
        return 3
    controlla_accesso(os.path.join(a.corpus, "web"), scrittura=True, nel_corpus=True)
    req = urllib.request.Request(a.url, headers={"User-Agent": "evidence-check/verifica.py", "Accept-Language": "it-IT,it"})
    apri = urllib.request.build_opener(urllib.request.ProxyHandler({}), _GestoreHTTP, _GestoreHTTPS, _SoloHTTP).open
    try:
        with apri(req, timeout=30) as r:
            grezzo = r.read(MAX_PAGINA + 1)
            tipo = r.headers.get("Content-Type", "")
            codifica = r.headers.get_content_charset() or "utf-8"
    except urllib.error.URLError as e:
        if isinstance(e.reason, IndirizzoNonPubblico):
            print("RIFIUTATO: %s (rete locale, privata o riservata)" % e.reason)
            return 3
        print("ERRORE: pagina non scaricata (%s)" % e)
        return 2
    except OSError as e:
        print("ERRORE: pagina non scaricata (%s)" % e)
        return 2
    if len(grezzo) > MAX_PAGINA:
        print("RIFIUTATO: la pagina supera %d MB" % (MAX_PAGINA // (1024 * 1024)))
        return 3
    host = re.sub(r"^https?://", "", a.url).split("/")[0]
    dom = host.split(":")[0].replace("www.", "")
    resto = a.url.split(host, 1)[-1]
    slug = re.sub(r"[^a-z0-9]+", "-", resto.lower())[:50].strip("-") or "home"
    breve = hashlib.sha256(a.url.encode("utf-8")).hexdigest()[:8]
    oggi = _dt.datetime.now(ROMA).strftime("%Y-%m-%d") if ROMA else _dt.date.today().isoformat()
    cartella = os.path.join(os.path.abspath(a.corpus), "web")
    os.makedirs(cartella, exist_ok=True)
    nome = "%s_%s_%s_%s.txt" % (dom, slug, breve, oggi)
    if os.path.exists(os.path.join(cartella, nome)) and not a.rifai:
        print("già nel corpus: web/%s (stesso indirizzo, stesso giorno): uso quello; --rifai per riscaricarlo in un file nuovo" % nome)
        return 0
    n = 2
    while os.path.exists(os.path.join(cartella, nome)):
        nome = "%s_%s_%s_%s-%d.txt" % (dom, slug, breve, oggi, n)
        n += 1
    if "pdf" in tipo:
        tmp = os.path.join(cartella, nome[:-4] + ".pdf")
        with open(tmp, "wb") as f:
            f.write(grezzo)
        testo, problema = testo_di(tmp)
        if testo is None:
            print("ATTENZIONE: PDF salvato in web/%s ma non convertito in testo (%s): non si può citare finché non si converte. "
                  "Sul Mac: brew install poppler, poi rifai lo scaricamento con --rifai" % (os.path.basename(tmp), problema))
            return 2
    else:
        try:
            testo = html_a_testo(grezzo.decode(codifica, errors="replace"))
        except LookupError:  # codifica dichiarata che Python non conosce
            testo = html_a_testo(grezzo.decode("utf-8", errors="replace"))
    intestazione = "URL: %s\nLetto il: %s (ora italiana)\nsha256 della pagina: %s\n---\n" % (a.url, ora_italiana(), hashlib.sha256(grezzo).hexdigest())
    with open(os.path.join(cartella, nome), "w", encoding="utf-8") as f:
        f.write(intestazione + testo)
    with open(os.path.join(os.path.abspath(a.corpus), "INDICE.tsv"), "a", encoding="utf-8") as f:
        f.write("\t".join(["web/" + nome, a.url, hashlib.sha256(grezzo).hexdigest(), str(len(grezzo)), str(testo.count("\n") + 1), ora_italiana()]) + "\n")
    print("salvato web/%s (%d righe di testo)" % (nome, testo.count("\n") + 1))


class Corpus:
    def __init__(self, radice):
        controlla_accesso(radice)
        self.radice = os.path.abspath(radice)
        self.file = {}
        for base, _, files in os.walk(self.radice):
            for nome in files:
                if nome == "INDICE.tsv" or not nome.endswith((".md", ".txt")):
                    continue
                p = os.path.join(base, nome)
                if riservato(p):
                    continue
                rel = os.path.relpath(p, self.radice)
                with open(p, encoding="utf-8", errors="replace") as f:
                    righe = f.read().split("\n")
                self.file[rel] = righe
        self._idx = None

    def indice(self):
        """dato → {file: set(righe)} per numeri, date, nomi, siti, targhe, ore."""
        if self._idx is not None:
            return self._idx
        idx = {}

        def metti(k, rel, n):
            idx.setdefault(k, {}).setdefault(rel, set()).add(n)

        for rel, righe in self.file.items():
            for n, riga in enumerate(righe, 1):
                for g, me, anno, _ in date_in(riga):
                    metti(("data", "%02d/%02d" % (g, me)), rel, n)
                    if anno:
                        metti(("data", "%02d/%02d/%d" % (g, me, anno)), rel, n)
                for m in ORA_RE.finditer(riga):
                    metti(("ora", "%02d:%s" % (int(m.group(1)), m.group(2))), rel, n)
                for m in re.finditer(r"(?<![\w])(\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:[.,]\d+)?)(?![\w])", riga):
                    for v in valori_numero_corpus(m.group(1)):
                        metti(("numero", v), rel, n)
                low = normalizza(riga)
                for m in URL_RE.finditer(riga):
                    metti(("sito", re.sub(r"^https?://", "", m.group(1).lower()).split("/")[0].replace("www.", "")), rel, n)
                for m in TARGA_RE.finditer(riga):
                    metti(("targa", m.group(1)), rel, n)
                for parola in set(re.findall(r"[a-zà-ÿ0-9&+\-]{3,}", low)):
                    metti(("parola", parola), rel, n)
        self._idx = idx
        return idx

    def trova(self, dato):
        tipo, chiave = dato[0], dato[1]
        idx = self.indice()
        if tipo == "nome":
            parole = re.findall(r"[a-zà-ÿ0-9&+\-]{3,}", chiave)
            if not parole:
                return {}
            ris = None
            for p in parole:
                pos = idx.get(("parola", p), {})
                ris = {f: set(r) for f, r in pos.items()} if ris is None else \
                    {f: ris[f] & pos[f] for f in ris if f in pos and ris[f] & pos[f]}
            return ris or {}
        if tipo == "data" and chiave.count("/") == 1:
            return idx.get(("data", chiave), {})
        return idx.get((tipo, chiave), {})

    def estratto(self, rel, a, b):
        righe = self.file[rel]
        return " ⏎ ".join(r.strip() for r in righe[a - 1:b] if r.strip())[:400]


# ---------------------------------------------------------------- elenco
def comando_elenco(a):
    elenco = leggi_jsonl(a.elenco)
    unita = {u["unita"]: u for u in leggi_jsonl(a.unita)}
    problemi, ids = [], set()
    per_unita = {}
    for i, r in enumerate(elenco, 1):
        for campo in ("id", "unita", "affermazione"):
            if not str(r.get(campo, "")).strip():
                problemi.append("riga %d: manca «%s»" % (i, campo))
        if r.get("id") in ids:
            problemi.append("riga %d: id ripetuto %s" % (i, r.get("id")))
        ids.add(r.get("id"))
        if r.get("unita") not in unita:
            problemi.append("riga %d: unità %s inesistente" % (i, r.get("unita")))
        per_unita.setdefault(r.get("unita"), []).append(r)
    scoperte, dati_persi = [], 0
    for uid, u in unita.items():
        aff = per_unita.get(uid, [])
        if not aff:
            scoperte.append(uid)
            continue
        testo_aff = " ".join(x["affermazione"] for x in aff)
        presenti = {(d[0], d[1]) for d in dati_di(testo_aff)}
        omessi = bool(re.search(r"\[(omess[oi]|numero …|IBAN …|telefono …)", testo_aff))
        for d in u["dati"]:
            if omessi and d[0] == "numero" and len(re.sub(r"\D", "", d[1])) >= 6:
                continue  # identificativo omesso di proposito e dichiarato fra []
            if (d[0], d[1]) not in presenti and d[0] != "nome":
                dati_persi += 1
                problemi.append("%s: il dato %s «%s» non compare in nessuna affermazione" % (uid, d[0], d[1]))
    for uid in scoperte:
        problemi.append("%s: nessuna affermazione (riga %s)" % (uid, unita[uid]["riga"]))
    print("elenco: %d affermazioni su %d unità; unità scoperte: %d; dati persi: %d; problemi: %d"
          % (len(elenco), len(unita), len(scoperte), dati_persi, len(problemi)))
    for p in problemi[:a.mostra]:
        print("  " + p)
    if len(problemi) > a.mostra:
        print("  … altri %d (usa --mostra)" % (len(problemi) - a.mostra))
    return 1 if problemi else 0


# ------------------------------------------------------------- controlla
def esito_script(aff, corpus, finestra=1):
    aff = re.sub(r"^\s*\[[^\]]*\]\s*", "", aff)  # il contesto fra [] non è un dato da cercare
    if re.match(r"\s*tema\s*:", aff, re.I):
        return {"esito": "SENZA DATI FORTI", "dati": 0, "nota": "riga «Tema:»: è un titolo, non un fatto"}
    dati = dati_di(aff)
    forti = [d for d in dati if d[2]]
    deboli = [d for d in dati if not d[2] and d[0] != "nome"]
    if not forti:
        return {"esito": "SENZA DATI FORTI", "dati": len(dati)}
    trovati = {d: corpus.trova(d) for d in forti + deboli}
    mancanti = [d for d in forti if not trovati[d]]
    if mancanti:
        return {"esito": "PARZIALE" if len(mancanti) < len(forti) else "ASSENTE",
                "mancanti": ["%s %s" % (d[0], d[1]) for d in mancanti]}
    # serve una finestra di ±finestra righe nello stesso file con tutti i dati forti e deboli
    candidati = None
    for d in forti + deboli:
        f_d = set(trovati[d])
        candidati = f_d if candidati is None else candidati & f_d
    for rel in sorted(candidati or []):
        righe_d = [trovati[d][rel] for d in forti + deboli]
        for n in sorted(righe_d[0]):
            if all(any(abs(n - m) <= finestra for m in rs) for rs in righe_d):
                a, b = max(1, n - finestra), n + finestra
                return {"esito": "TROVATO", "fonte_file": rel, "righe": "%d-%d" % (a, b),
                        "citazione": corpus.estratto(rel, a, b), "dati": len(forti) + len(deboli)}
    return {"esito": "SPARSO", "nota": "dati presenti nel corpus ma non nella stessa riga o vicini"}


def comando_controlla(a):
    corpus = Corpus(a.corpus)
    elenco = leggi_jsonl(a.elenco)
    registro, residuo, conta = [], [], {}
    for r in elenco:
        es = esito_script(r["affermazione"], corpus, a.finestra)
        conta[es["esito"]] = conta.get(es["esito"], 0) + 1
        if es["esito"] == "TROVATO" and a.scrivi_corretti and a.registro:
            registro.append({
                "id": r["id"], "lotto": r.get("lotto", ""), "file": r.get("file", ""), "sezione": r.get("sezione", ""),
                "riga": r.get("riga", ""), "affermazione": r["affermazione"], "classe": "CORRETTO",
                "fonte": "%s, righe %s" % (es["fonte_file"], es["righe"]), "fonte_file": es["fonte_file"],
                "citazione": es["citazione"], "tentativi": "verifica.py controlla: tutti i dati dell'affermazione nella stessa riga del corpus",
                "nota": "corrispondenza di testo dello script: da ricontrollare a campione", "metodo": "script",
                "classe_agente": "",
            })
        else:
            x = dict(r)
            x["indizio_script"] = es
            residuo.append(x)
    if registro:
        if os.path.exists(a.registro) and os.path.getsize(a.registro) > 0:
            raise SystemExit("ERRORE: %s esiste già e non è vuoto: lo script non sovrascrive i registri" % a.registro)
        scrivi_jsonl(a.registro, registro)
    if os.path.exists(a.residuo) and os.path.getsize(a.residuo) > 0 and not a.sovrascrivi:
        raise SystemExit("ERRORE: %s esiste già: usa --sovrascrivi se vuoi rifarlo" % a.residuo)
    scrivi_jsonl(a.residuo, residuo)
    print("controlla: %d affermazioni → %s; al registro come CORRETTO (script): %d; all'agente con indizi: %d"
          % (len(elenco), ", ".join("%s %d" % kv for kv in sorted(conta.items())), len(registro), len(residuo)))


# -------------------------------------------------------------- registro
def controlla_riga(r, corpus=None, vecchio=False):
    p = []
    for c in CAMPI_REGISTRO:
        if c not in r:
            p.append("manca il campo «%s»" % c)
    if not vecchio:
        for c in CAMPI_NUOVI:
            if c not in r:
                p.append("manca il campo «%s»" % c)
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,60}", str(r.get("id", ""))):
        p.append("id «%s» non valido (lettere, cifre, punto, trattino, fino a 60)" % str(r.get("id", ""))[:60])
    if maschera(str(r.get("citazione", "")) + " ⏎ " + str(r.get("nota", "")))[1]:
        p.append("citazione o nota con un IBAN, un telefono o un numero lungo: va tagliata prima del numero")
    cl = r.get("classe", "")
    if cl not in CLASSI:
        p.append("classe «%s» fuori dall'elenco" % cl)
    fonte = str(r.get("fonte", "")).strip()
    tent = str(r.get("tentativi", "")).strip()
    if cl in CON_FONTE and (not fonte or fonte in ("—", "-", "nessuna")):
        if len(str(r.get("nota_coordinatore", "")).strip()) >= 30:
            fonte = str(r["nota_coordinatore"])  # fonte scritta dal coordinatore nella sua nota
        else:
            p.append("classe %s senza fonte" % cl)
    rimando = re.match(r"(come|vedi)\s+[A-Za-z0-9]+-\d+", tent, re.I)
    if cl == "NON VERIFICABILE" and len(tent) < 15 and not rimando:
        p.append("NON VERIFICABILE senza tentativi scritti")
    aff = str(r.get("affermazione", "")).lower()
    negativo = re.search(r"\bnon (c'è|ci sono|risult|è (stat|arrivat|collegat)|ha |hanno )|\bnon trovat|\bnessun[oa]?\b|\bmai\b|\bmanca|\bmancant|\bassent", aff)
    if negativo and cl in VERIFICABILI and len(tent) < 15 and not rimando:
        p.append("affermazione in negativo senza tentativi scritti")
    if cl.startswith("CALCOLO") and not re.search(r"\d", fonte + tent):
        p.append("calcolo senza numeri né ingressi")
    if not vecchio and corpus is not None:
        ff, cit = str(r.get("fonte_file", "")).strip(), str(r.get("citazione", "")).strip()
        if cl in CON_FONTE and cl != "DETTO DAL TITOLARE" and not ff and not re.match(r"(web|gmail|drive|calendar|chat|titolare|calcolo)\s*:", fonte.lower()):
            p.append("fonte fuori dal corpus senza prefisso (web:, gmail:, drive:, calendar:, chat:, titolare:, calcolo:)")
        if ff:
            if ff not in corpus.file:
                p.append("fonte_file «%s» non è nel corpus" % ff)
            elif cit:
                pezzi = [x.strip() for x in cit.split("⏎")] if "⏎" in cit else [cit]
                testo_f = normalizza(" ".join(corpus.file[ff]))
                for pz in pezzi:
                    if len(pz) >= 3 and normalizza(pz) not in testo_f:
                        p.append("citazione non trovata in %s: «%s»" % (ff, pz[:80]))
                        break
            elif cl in CON_FONTE:
                p.append("fonte_file senza citazione")
    return p


def comando_aggiungi(a):
    controlla_registro(a.registro)
    r = json.loads(a.riga)
    corpus = Corpus(a.corpus) if a.corpus else None
    problemi = controlla_riga(r, corpus)
    if os.path.exists(a.registro) and any(x.get("id") == r.get("id") for x in leggi_jsonl(a.registro)):
        problemi.append("id %s già nel registro" % r.get("id"))
    if problemi:
        print("RIFIUTATA %s:" % r.get("id"))
        for x in problemi:
            print("  - " + x)
        return 1
    r.setdefault("scritta_il", ora_italiana())
    os.makedirs(os.path.dirname(os.path.abspath(a.registro)), exist_ok=True)
    with open(a.registro, "a", encoding="utf-8") as f:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("ok %s %s" % (r["id"], r["classe"]))
    return 0


def comando_correggi(a):
    controlla_registro(a.registro)
    righe = leggi_jsonl(a.registro)
    nuova = json.loads(a.riga)
    pos = [i for i, r in enumerate(righe) if r.get("id") == nuova.get("id")]
    if not pos:
        print("RIFIUTATA: id %s non è nel registro (per una riga nuova si usa aggiungi)" % nuova.get("id"))
        return 1
    corpus = Corpus(a.corpus) if a.corpus else None
    problemi = controlla_riga(nuova, corpus)
    if not a.motivo or len(a.motivo.strip()) < 10:
        problemi.append("manca --motivo (almeno 10 caratteri)")
    if problemi:
        print("RIFIUTATA %s:" % nuova.get("id"))
        for x in problemi:
            print("  - " + x)
        return 1
    vecchia = righe[pos[0]]
    storico = a.registro + ".storico.jsonl"
    with open(storico, "a", encoding="utf-8") as f:
        f.write(json.dumps({"id": vecchia["id"], "sostituita_il": ora_italiana(), "motivo": a.motivo, "riga_prima": vecchia}, ensure_ascii=False) + "\n")
    nuova.setdefault("scritta_il", vecchia.get("scritta_il", ""))
    nuova["corretta_il"] = ora_italiana()
    righe[pos[0]] = nuova
    tmp = a.registro + ".tmp"
    scrivi_jsonl(tmp, righe)
    os.replace(tmp, a.registro)
    print("corretta %s: %s → %s; la riga di prima è in %s" % (nuova["id"], vecchia.get("classe"), nuova.get("classe"), os.path.basename(storico)))
    return 0


def comando_registro(a):
    corpus = Corpus(a.corpus) if a.corpus else None
    tot, cattive = 0, 0
    for percorso in a.registri:
        righe = leggi_jsonl(percorso)
        ids = [r.get("id") for r in righe]
        doppi = sorted({i for i in ids if ids.count(i) > 1})
        prob_file = 0
        for r in righe:
            pr = controlla_riga(r, corpus, a.vecchio)
            if pr:
                prob_file += 1
                if not a.conta:
                    print("%s %s: %s" % (os.path.basename(percorso), r.get("id"), "; ".join(pr)))
        if doppi:
            print("%s: id ripetuti %s" % (os.path.basename(percorso), ", ".join(doppi)))
        print("%s: %d righe, %d con problemi%s" % (os.path.basename(percorso), len(righe), prob_file, ", id ripetuti %d" % len(doppi) if doppi else ""))
        tot += len(righe)
        cattive += prob_file + len(doppi)
    print("totale: %d righe, %d problemi" % (tot, cattive))
    return 1 if cattive else 0


def comando_campione(a):
    righe = leggi_jsonl(a.registro)
    rnd = random.Random(a.seme)
    scelte = {}
    for r in righe[:a.prime]:
        scelte[r["id"]] = "prime %d" % a.prime
    for r in righe:
        if r["classe"] in ERRORI + ["SUPERATO"]:
            scelte.setdefault(r["id"], r["classe"])
    nv = [r["id"] for r in righe if r["classe"] == "NON VERIFICABILE" and r["id"] not in scelte]
    if len(nv) > a.max_nv:  # oltre la soglia, un campione dei NON VERIFICABILE
        nv = rnd.sample(nv, a.max_nv)
    for i in nv:
        scelte[i] = "NON VERIFICABILE"
    corr_agente = [r["id"] for r in righe if r["classe"] == "CORRETTO" and r.get("metodo") != "script" and r["id"] not in scelte]
    corr_script = [r["id"] for r in righe if r.get("metodo") == "script" and r["id"] not in scelte]
    for lista, quota, minimo, motivo in ((corr_agente, 0.10, 3, "10% dei CORRETTO"), (corr_script, a.quota_script, 5, "quota dei CORRETTO dello script")):
        k = min(len(lista), max(minimo, int(round(len(lista) * quota + 0.4999))))
        for i in rnd.sample(lista, k):
            scelte[i] = motivo
    ordine = [r["id"] for r in righe if r["id"] in scelte]
    scrivi_jsonl(a.out, [dict(r, motivo_ricontrollo=scelte[r["id"]]) for r in righe if r["id"] in scelte])
    motivi = {}
    for i in ordine:
        motivi[scelte[i]] = motivi.get(scelte[i], 0) + 1
    print("campione (seme %s): %d righe su %d → %s; %s" % (a.seme, len(ordine), len(righe), a.out,
                                                          ", ".join("%s %d" % kv for kv in motivi.items())))


def conteggi(righe):
    c = {k: 0 for k in CLASSI}
    for r in righe:
        c[r["classe"]] = c.get(r["classe"], 0) + 1
    ver = sum(c[k] for k in VERIFICABILI)
    err = sum(c[k] for k in ERRORI)
    return c, ver, err


def comando_conta(a):
    tot = []
    intest = ["Lotto", "Affermazioni"] + CLASSI + ["Tasso d'errore"]
    print("| " + " | ".join(intest) + " |")
    print("|" + "---|" * len(intest))

    def riga(nome, rr):
        c, ver, err = conteggi(rr)
        tasso = ("%.1f%%" % (100.0 * err / ver)).replace(".", ",") if ver else "—"
        print("| %s | %s | %s | %s |" % (nome, fmt(len(rr)), " | ".join(fmt(c[k]) for k in CLASSI), tasso))
        return ver, err

    for p in a.registri:
        rr = leggi_jsonl(p)
        tot += rr
        riga(os.path.splitext(os.path.basename(p))[0], rr)
    ver, err = riga("**Totale**", tot)
    print("\nTasso d'errore = (ERRATO + CALCOLO ERRATO) / verificabili = %s / %s" % (fmt(err), fmt(ver)))


def fmt(n):
    return "{:,}".format(n).replace(",", ".")


# ----------------------------------------------------------------- prove
def impronta_prova(sale, pid, classe, fonte_file):
    return hashlib.sha256(("%s|%s|%s|%s" % (sale, pid, classe, fonte_file)).encode("utf-8")).hexdigest()


def comando_prove(a):
    with open(a.chiave, encoding="utf-8") as f:
        chiave = json.load(f)
    risposte = {r["id"]: r for r in leggi_jsonl(a.risposte)}
    giuste, dettagli = 0, []
    for pid, accettate in chiave["impronte"].items():
        r = risposte.get(pid)
        if not r:
            dettagli.append("%s: nessuna risposta" % pid)
            continue
        h = impronta_prova(chiave["sale"], pid, r.get("classe", ""), str(r.get("fonte_file", "")).strip())
        if h in accettate:
            giuste += 1
            continue
        # la classe da sola è giusta? (si prova con le fonti accettate, senza rivelarle)
        classe_ok = impronta_prova(chiave["sale"], pid, r.get("classe", ""), "*") in chiave.get("classi", {}).get(pid, [])
        dettagli.append("%s: %s" % (pid, "classe giusta, fonte_file non fra quelle attese" if classe_ok else "classe sbagliata"))
    n = len(chiave["impronte"])
    print("prove: %d/%d giuste" % (giuste, n))
    for d in dettagli:
        print("  " + d)
    return 0 if giuste == n else 1


def comando_crea_chiave(a):
    voci = leggi_jsonl(a.soluzioni)
    sale = a.sale or hashlib.sha256(os.urandom(16)).hexdigest()[:16]
    impronte, classi = {}, {}
    for v in voci:
        fonti = v.get("fonte_file", "")
        fonti = fonti if isinstance(fonti, list) else [fonti]
        impronte[v["id"]] = [impronta_prova(sale, v["id"], v["classe"], ff) for ff in fonti]
        classi[v["id"]] = [impronta_prova(sale, v["id"], v["classe"], "*")]
    chiave = {"sale": sale, "creata_il": ora_italiana(), "impronte": impronte, "classi": classi}
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(chiave, f, ensure_ascii=False, indent=1)
    print("chiave con %d prove → %s" % (len(voci), a.out))


# ------------------------------------------------------------- confronta
def comando_confronta(a):
    corpus = Corpus(a.corpus)
    righe = leggi_jsonl(a.registro)
    conta, falsi = {}, []
    for r in righe:
        es = esito_script(r["affermazione"], corpus, a.finestra)
        conta[es["esito"]] = conta.get(es["esito"], 0) + 1
        if es["esito"] == "TROVATO" and r["classe"] not in ("CORRETTO", "CALCOLO CORRETTO", "DETTO DAL TITOLARE"):
            falsi.append((r["id"], r["classe"], r["affermazione"][:90], es["fonte_file"]))
    trovati = conta.get("TROVATO", 0)
    print("%s: %d righe; esiti dello script: %s" % (os.path.basename(a.registro), len(righe), ", ".join("%s %d" % kv for kv in sorted(conta.items()))))
    print("falsi «trovati» (lo script dice TROVATO, il registro ricontrollato no): %d su %d trovati (%s)"
          % (len(falsi), trovati, ("%.1f%%" % (100.0 * len(falsi) / trovati)).replace(".", ",") if trovati else "—"))
    for f in falsi[:a.mostra]:
        print("  %s %s «%s» ← %s" % f)



# ------------------------------------------------------- restano, dividi
def comando_restano(a):
    fatti = set()
    for p in a.registri:
        if os.path.exists(p):
            fatti |= {r.get("id") for r in leggi_jsonl(p)}
    elenco = leggi_jsonl(a.elenco)
    resto = [r for r in elenco if r["id"] not in fatti]
    scrivi_jsonl(a.out, resto)
    print("restano %d affermazioni su %d (fatte %d) → %s" % (len(resto), len(elenco), len(elenco) - len(resto), a.out))


def comando_dividi(a):
    elenco = leggi_jsonl(a.elenco)
    if a.prime:
        scrivi_jsonl(a.base + "-prime.jsonl", elenco[:a.prime])
        elenco_resto = elenco[a.prime:]
        scrivi_jsonl(a.base + "-dopo.jsonl", elenco_resto)
        print("prime %d → %s-prime.jsonl; altre %d → %s-dopo.jsonl" % (min(a.prime, len(elenco)), a.base, len(elenco_resto), a.base))
        return
    n = max(1, a.parti)
    passo = -(-len(elenco) // n)
    for i in range(n):
        pezzo = elenco[i * passo:(i + 1) * passo]
        scrivi_jsonl("%s-%d.jsonl" % (a.base, i + 1), pezzo)
        print("parte %d: %d affermazioni (%s … %s)" % (i + 1, len(pezzo), pezzo[0]["id"] if pezzo else "-", pezzo[-1]["id"] if pezzo else "-"))


def comando_unisci(a):
    ordine = {r["id"]: i for i, r in enumerate(leggi_jsonl(a.elenco))}
    tutte, viste, doppie = [], set(), []
    for p in a.registri:
        for r in leggi_jsonl(p):
            if r["id"] in viste:
                doppie.append(r["id"])
                continue
            viste.add(r["id"])
            tutte.append(r)
    if doppie:
        raise SystemExit("ERRORE: id in più registri: %s" % ", ".join(doppie[:20]))
    if os.path.exists(a.out) and os.path.getsize(a.out) > 0:
        raise SystemExit("ERRORE: %s esiste già: lo script non sovrascrive i registri" % a.out)
    fuori = [r["id"] for r in tutte if r["id"] not in ordine]
    tutte.sort(key=lambda r: ordine.get(r["id"], 10 ** 9))
    scrivi_jsonl(a.out, tutte)
    mancano = len(ordine) - len([i for i in viste if i in ordine])
    print("uniti %d registri: %d righe → %s; mancano %d affermazioni dell'elenco; id fuori elenco: %d"
          % (len(a.registri), len(tutte), a.out, mancano, len(fuori)))


PAROLE_DECISIONE = re.compile(r"\b(decis[oaie]|decide|scelt[oaie]|approvat[oaie]|approva|scadenz[ae]|entro|deadline|firmat[oaie]|incass|pagat[oaie]|paga|versat[oaie]|bonific|rata|rate|saldo|accont|tass[ae]|impost[ae]|€|euro|canon[ei]|spes[ae]|cost[oai]|prezz[oi]|valore|pagava|studio|notai[oa]|avvocat[oa]|soci[oa]|referente|presidente|consiglier[ea]|amministrator[ea]|titolare|intestat[oa]|non risult\w*|non c'è|nessun[oa]?|manca|mancant[ei]|da confermare|da verificare)\b", re.I)


def comando_nuove(a):
    """Unità non coperte dai registri di una verifica precedente dello stesso file."""
    vecchie = {}
    for percorso in a.registri:
        for r in leggi_jsonl(percorso):
            chiave = os.path.basename(str(r.get("file", "")))
            vecchie.setdefault(chiave, []).append(r.get("affermazione", ""))
    dati_vecchi = {k: {(d[0], d[1]) for d in dati_di(" ".join(v))} for k, v in vecchie.items()}
    testi_vecchi = {k: normalizza(" ".join(v)) for k, v in vecchie.items()}
    tenute, coperte, per_file = [], 0, {}
    for u in leggi_jsonl(a.unita):
        k = os.path.basename(u["file"])
        forti = {(d[0], d[1]) for d in u["dati"] if d[0] != "nome"}
        if k not in vecchie:
            nuova = True
        elif forti:
            nuova = not forti <= dati_vecchi[k]
        else:
            nuova = normalizza(re.sub(r"\[[^\]]*\]", "", u["testo"]))[:80] not in testi_vecchi[k]
        pf = per_file.setdefault(u["file"], [0, 0])
        if nuova:
            tenute.append(u); pf[0] += 1
        else:
            coperte += 1; pf[1] += 1
    scrivi_jsonl(a.out, tenute)
    print("nuove: %d unità da verificare, %d già coperte dai registri precedenti (%d registri, %d affermazioni) → %s"
          % (len(tenute), coperte, len(a.registri), sum(len(v) for v in vecchie.values()), a.out))
    for f, (t, c) in sorted(per_file.items()):
        print("  %s: %d nuove, %d coperte%s" % (f, t, c, "" if os.path.basename(f) in vecchie else " (file assente dai registri: tutto nuovo)"))
    return 0


def comando_filtra(a):
    """Perimetro «soldi e decisioni»: tiene le unità con importi, date, parole di decisione,
    ruoli delle persone e affermazioni in negativo («non risulta», «manca», «da confermare»)."""
    unita = leggi_jsonl(a.unita)
    tenute, scartate = [], []
    for u in unita:
        ha_dati = any(d[0] in ("numero", "data", "targa") for d in u["dati"])
        ha_parole = bool(PAROLE_DECISIONE.search(u.get("contesto", "") + " " + u["testo"]))
        (tenute if (ha_dati or ha_parole) else scartate).append(u)
    scrivi_jsonl(a.out, tenute)
    if a.scartate:
        scrivi_jsonl(a.scartate, scartate)
    per_file = {}
    for u in tenute:
        per_file[u["file"]] = per_file.get(u["file"], 0) + 1
    print("perimetro soldi e decisioni: tenute %d unità su %d (%s); fuori %d" % (
        len(tenute), len(unita), ", ".join("%s %d" % kv for kv in sorted(per_file.items())), len(scartate)))


# ---------------------------------------------------------------- calcola
_OPERATORI = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
              ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
              ast.USub: operator.neg, ast.UAdd: operator.pos}
_FUNZIONI = {"round": round, "abs": abs, "min": min, "max": max}
MAX_VALORE = 1e15


def calcola_espressione(testo):
    """Valuta un conto aritmetico senza eseguire codice: solo numeri, operatori, parentesi e quattro funzioni.
    Ogni risultato intermedio resta sotto 1e15 in valore assoluto ed esponenti oltre 10 sono rifiutati."""
    def val(n):
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            x = n.value
        elif isinstance(n, ast.BinOp) and type(n.op) in _OPERATORI:
            sinistra, destra = val(n.left), val(n.right)
            if isinstance(n.op, ast.Pow) and abs(destra) > 10:
                raise ValueError("esponente oltre 10")
            x = _OPERATORI[type(n.op)](sinistra, destra)
        elif isinstance(n, ast.UnaryOp) and type(n.op) in _OPERATORI:
            x = _OPERATORI[type(n.op)](val(n.operand))
        elif isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in _FUNZIONI and not n.keywords:
            argomenti = [val(y) for y in n.args]
            if n.func.id == "round" and len(argomenti) > 1 and not (type(argomenti[1]) is int and abs(argomenti[1]) <= 15):
                raise ValueError("round accetta da -15 a 15 cifre")
            x = _FUNZIONI[n.func.id](*argomenti)
        else:
            raise ValueError("elemento non ammesso: %s" % type(n).__name__)
        if type(x) not in (int, float):
            raise ValueError("risultato non reale")
        if abs(x) > MAX_VALORE:
            raise ValueError("risultato fuori scala")
        return x

    if len(testo) > 500:
        raise ValueError("espressione oltre 500 caratteri")
    return val(ast.parse(testo.strip(), mode="eval").body)


def comando_calcola(a):
    try:
        risultato = calcola_espressione(a.espressione)
    except (ValueError, SyntaxError, TypeError, ZeroDivisionError, OverflowError) as e:
        print("RIFIUTATO: %s (%s)" % (a.espressione, e))
        return 1
    print("calcolo: %s = %s" % (a.espressione, risultato))
    return 0


# ------------------------------------------------------------------ main
def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    chiave = os.environ.get("ANTHROPIC_API_KEY", "")
    if len(chiave) >= 8 and any(chiave in str(x) for x in argv):  # un agente non può far uscire la chiave da qui
        print("RIFIUTATO: un argomento contiene la chiave API")
        return 2
    p = argparse.ArgumentParser(description="evidence-check: verifica.py, versione " + VERSIONE)
    s = p.add_subparsers(dest="cmd", required=True)

    x = s.add_parser("unita"); x.add_argument("file", nargs="+"); x.add_argument("--righe"); x.add_argument("--lotto", required=True); x.add_argument("--base", help="cartella da cui si calcola il nome dei file nel registro")
    x.add_argument("--nome", help="nome del file da scrivere nel registro (percorso relativo al progetto)"); x.add_argument("--out", required=True)
    x = s.add_parser("regole"); x.add_argument("file", nargs="+"); x.add_argument("--righe"); x.add_argument("--conta", action="store_true"); x.add_argument("--severo", action="store_true")
    x = s.add_parser("corpus"); x.add_argument("--da", nargs="+", required=True, help="cartelle o file, anche etichetta=percorso"); x.add_argument("--escludi", nargs="*"); x.add_argument("--out", required=True)
    x = s.add_parser("scarica"); x.add_argument("url"); x.add_argument("--corpus", required=True); x.add_argument("--rifai", action="store_true")
    x = s.add_parser("elenco"); x.add_argument("elenco"); x.add_argument("--unita", required=True); x.add_argument("--mostra", type=int, default=30)
    x = s.add_parser("controlla"); x.add_argument("elenco"); x.add_argument("--corpus", required=True); x.add_argument("--registro"); x.add_argument("--residuo", required=True)
    x.add_argument("--finestra", type=int, default=1); x.add_argument("--sovrascrivi", action="store_true")
    x.add_argument("--scrivi-corretti", action="store_true", help="scrive al registro come CORRETTO le righe TROVATO; usarlo solo se «confronta» dà al massimo il 2%% di falsi su un registro ricontrollato (in un collaudo erano il 22-44%%, quindi è spento)")
    x = s.add_parser("aggiungi"); x.add_argument("registro"); x.add_argument("--riga", required=True, help="una riga JSON"); x.add_argument("--corpus")
    x = s.add_parser("correggi"); x.add_argument("registro"); x.add_argument("--riga", required=True); x.add_argument("--motivo", required=True); x.add_argument("--corpus")
    x = s.add_parser("registro"); x.add_argument("registri", nargs="+"); x.add_argument("--corpus"); x.add_argument("--vecchio", action="store_true", help="formato del 28/10, senza i campi nuovi"); x.add_argument("--conta", action="store_true")
    x = s.add_parser("campione"); x.add_argument("registro"); x.add_argument("--seme", required=True); x.add_argument("--prime", type=int, default=10)
    x.add_argument("--quota-script", type=float, default=0.20); x.add_argument("--out", required=True)
    x.add_argument("--max-nv", type=int, default=30, help="NON VERIFICABILE da ricontrollare al massimo (oltre, a campione)")
    x = s.add_parser("conta"); x.add_argument("registri", nargs="+")
    x = s.add_parser("prove"); x.add_argument("risposte"); x.add_argument("--chiave", required=True)
    x = s.add_parser("crea-chiave"); x.add_argument("soluzioni"); x.add_argument("--out", required=True); x.add_argument("--sale")
    x = s.add_parser("confronta"); x.add_argument("registro"); x.add_argument("--corpus", required=True); x.add_argument("--finestra", type=int, default=1); x.add_argument("--mostra", type=int, default=15)
    x = s.add_parser("restano"); x.add_argument("elenco"); x.add_argument("--registri", nargs="+", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("dividi"); x.add_argument("elenco"); x.add_argument("--base", required=True); x.add_argument("--parti", type=int, default=2); x.add_argument("--prime", type=int, default=0)
    x = s.add_parser("filtra"); x.add_argument("unita"); x.add_argument("--out", required=True); x.add_argument("--scartate")
    x = s.add_parser("unisci"); x.add_argument("registri", nargs="+"); x.add_argument("--elenco", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("nuove"); x.add_argument("unita"); x.add_argument("--registri", nargs="+", required=True); x.add_argument("--out", required=True)
    x = s.add_parser("calcola", help="conto aritmetico senza codice: python3 verifica.py calcola \"675*12*1.22\""); x.add_argument("espressione")
    s.add_parser("versione")

    a = p.parse_args(argv)
    if a.cmd == "versione":
        print("verifica.py " + VERSIONE)
        return 0
    f = {"unita": comando_unita, "regole": comando_regole, "corpus": comando_corpus, "scarica": comando_scarica,
         "elenco": comando_elenco, "controlla": comando_controlla, "aggiungi": comando_aggiungi, "correggi": comando_correggi,
         "registro": comando_registro, "campione": comando_campione, "conta": comando_conta,
         "prove": comando_prove, "crea-chiave": comando_crea_chiave, "confronta": comando_confronta,
         "restano": comando_restano, "dividi": comando_dividi, "unisci": comando_unisci, "filtra": comando_filtra, "nuove": comando_nuove,
         "calcola": comando_calcola}[a.cmd]
    return f(a) or 0


if __name__ == "__main__":
    sys.exit(main())
