# Glossary: Italian → English

Code, messages and agent prompts are in Italian. This table maps the names you meet to English.

## Commands of `coordina.py`

| Italian | English alias | What it does |
|---|---|---|
| `controlla` | `check` | spends nothing: files, key, engine, monthly limit, cost estimate |
| `esegui` | `run` | runs one batch, phases A–G |
| `verifica` | `verify` | re-reads a finished batch: register, counts against the expected ones, hashes |
| `catena` | `chain` | runs several orders in a row; the next starts only if the previous one passes `verify` |
| `riprendi` | `resume` | finishes a batch stopped in phase F: only the missing claims, then phase G |
| `versione` | `version` | prints the version |

## Commands of `verifica.py`

| Italian | English | What it does |
|---|---|---|
| `unita` | units | splits a file into units (table cell, list item, sentence) with their data and rule warnings; masks IBANs, phones, long ids |
| `regole` | rules | checks four writing rules: time zone, quoted articles, draft dates, "missing" without where it was searched |
| `corpus` | corpus | copies the sources as text into `corpus/` with `INDICE.tsv` (index) and hashes |
| `scarica` | fetch | saves a web page into the corpus with URL, date and time; refused when the corpus is closed |
| `elenco` | claim list check | every unit has a claim and no number or date is lost |
| `controlla` | clues | looks for the data of each claim in the corpus; nothing is written to the register by default |
| `aggiungi` | add | validates one register row and appends it (quote checked against the source file) |
| `correggi` | amend | replaces a row, validated the same way; the old row goes to the history file |
| `registro` | register check | checks a whole register |
| `campione` | sample | picks rows to re-check: first N, all errors, not-verifiable up to a limit, a share of the correct ones |
| `conta` | count | counts per class and error rate |
| `prove` | fixed tests | scores the verifier's answers against the hashed key |
| `crea-chiave` | make key | builds the hashed key from the solutions |
| `confronta` | compare | measures the script's "found" against a re-checked register |
| `restano` | remaining | claims of the list not yet in the register |
| `dividi` | split | first N rows, then parts |
| `unisci` | merge | merges part registers in list order, no duplicates |
| `filtra` | filter | keeps units with amounts, dates or decision words |
| `nuove` | new only | keeps units not covered by an earlier register of the same file |
| `calcola` | calculate | evaluates an arithmetic expression (numbers, operators, brackets, round/abs/min/max) without running code |

## Phases

| Phase | Italian name | English |
|---|---|---|
| A | unità, corpus | units, corpus |
| B | elenco (estrattore) | claim list (extractor) |
| C | indizi, divisione | clues, split |
| D | prove fisse | fixed tests |
| E | prime righe e ricontrollo | first rows and re-check |
| F | parti | parts |
| G | unione, campione, ricontrollo, conteggi | merge, sample, re-check, counts |

## Classes

| Italian | English |
|---|---|
| CORRETTO | correct |
| ERRATO | wrong |
| CALCOLO CORRETTO | calculation correct |
| CALCOLO ERRATO | calculation wrong |
| SUPERATO | superseded |
| DATATO | dated (true at a given date) |
| DETTO DAL TITOLARE | stated by the owner |
| NON VERIFICABILE | not verifiable |
| VALUTAZIONE | judgement |

## Script clues

| Italian | English |
|---|---|
| TROVATO | found: all strong data within ±1 line of the same file |
| PARZIALE | partial: some strong data missing |
| SPARSO | scattered: data present but not close together |
| ASSENTE | absent |
| SENZA DATI FORTI | no strong data to look for |

## Register fields

| Italian | English |
|---|---|
| id, lotto | id, batch |
| file, sezione, riga | file, section, line |
| affermazione | claim |
| classe | class |
| fonte, fonte_file | source (readable), source file in the corpus |
| citazione | quote |
| tentativi | attempts (searches tried) |
| nota | note |
| metodo | method: `agente` (agent), `script`, `coordinatore` (coordinator) |
| classe_agente | class given by the agent |
| nota_coordinatore | coordinator's note |

## Order fields

| Italian | English |
|---|---|
| lotto, sigla, titolo | batch name, receipt tag, title |
| unita.file, unita.nomi, unita.cerca_in, unita.allinea, unita.pronte, unita.righe, unita.nome, unita.base | document files; or file names, where to search them, export folder to prefer, ready-made units; line range, name to record, base folder |
| corpus.da, corpus.copia_da | source folders (`label=path`); or a ready corpus to copy |
| per_parte, prime, agenti_insieme, unita_per_estrattore | claims per part, first rows, agents at once, units per extractor |
| tetto_usd, tetto_agente_usd | spending cap per batch, per agent |
| senza_web | no web for this batch |
| prove.elenco, prove.chiave, prove.corpus, prove.fare | fixed tests: claims, hashed key, corpus, whether to run them |
| attesi | expected counts: claims, errors, fixed tests, extractor claims, units |
| stima | estimate: tokens and $ per claim, its source |
| elenco_per_verifica | a given claim list to verify instead of the extractor's |
| nuove_da_registri, filtra, regole_lotto | only units not covered by earlier registers; filter; batch-specific rules for the agents |
| riservati | files the agents may not read (the fixed-test key and the solutions beside it are always denied) |
| domini_web | domains an agent's `scarica` may fetch from (empty: none; run by hand, `scarica` takes any public address) |
| max_cambiate_prime, seme, copia_esito | classes the re-checker may change in the first rows; sample seed; folder where the outcome is copied |

## Files of a batch (`lotti/<batch>/`)

| Italian | English |
|---|---|
| ESITO-<lotto>.md | outcome |
| PUNTO.md | stop note: where it stopped and why |
| DIARIO.txt | log, one line per step |
| AVANZAMENTO.json | progress (same content as the receipt) |
| IMPRONTE.txt | SHA-256 hashes of outcome and register |
| registro-N.jsonl, <lotto>.jsonl | part registers, final register |
| ricevute/esiti, ricevute/registro | receipts, log of every agent call |

## Agents

| Italian | English | Model in the front matter |
|---|---|---|
| estrattore | extractor | Haiku, low effort |
| verificatore | verifier | Opus, high effort |
| ricontrollore | re-checker | Opus, high effort |
