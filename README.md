# evidence-check

[![tests](https://github.com/egidiopasquinetti/evidence-check/actions/workflows/prove.yml/badge.svg)](https://github.com/egidiopasquinetti/evidence-check/actions/workflows/prove.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Checks a document claim by claim against its primary sources. A deterministic Python script does everything that can be counted; three Claude agents do only what needs reading. Before each batch the verifier must pass a set of fixed tests, a second agent re-reads a sample, and a spending cap stops the run before it overspends.

Extracted from a private system. The code is the same; everything personal was removed and the example data in `examples/` is invented.

## The problem

Documents written with an LLM mix correct facts with plausible wrong ones: a price taken from the wrong supplier, a date off by two days, a yearly total that does not add up. Re-reading everything by hand does not scale, and asking the same model "is this right?" does not help. evidence-check splits the document into atomic claims, looks for each one in a closed corpus of primary sources, and writes a register where every row has a class, a source file and an exact quote that the script confirms is really in that file.

## How it works

```mermaid
flowchart LR
  A[A. Units<br/>script] --> B[B. Claim list<br/>extractor agent]
  B --> C[C. Clues<br/>script]
  C --> D{D. Fixed tests<br/>verifier agent}
  D -- full score --> E[E. First rows<br/>verifier + re-checker]
  D -- any miss --> X[Stop: PUNTO.md]
  E --> F[F. Remaining parts<br/>verifiers in parallel]
  F --> G[G. Merge, sample,<br/>re-check, count]
```

- **Script first.** `verifica.py unita` splits the document into units and masks IBANs, phone numbers and long identifiers before any agent sees them. `verifica.py elenco` rejects a claim list that drops a number or a date. `verifica.py controlla` tells the agent where the data of each claim appear in the corpus.
- **A found number is only a clue.** The script never writes a row as correct on its own: in the example, a wrong insurance excess is "found", but in the other supplier's quote.
- **Rows go through the script.** Agents write the register only with `verifica.py aggiungi`, which rejects a row without a source, a quote that is not in the source file, or a "not verifiable" without the searches tried. Corrections go through `correggi`, which keeps the old row.
- **Gates.** The fixed tests have a hashed answer key and the batch stops if the verifier misses one. The re-checker reads the first rows and a seeded sample, and the batch stops if it changes more than one class among the first rows. Every gate that stops a batch writes `PUNTO.md`, and a batch stopped in phase F can be finished with `resume`.
- **Narrow permissions.** Agents run with project settings only. They read only inside the working folder (Grep and Glob are not granted beyond it, and `~/.ssh`, `~/.claude` and similar folders are denied); with the file tools they write only the claim list of their own batch, registers go through `verifica.py` and the corpus changes only through `scarica`; from the shell they can run six `verifica.py` commands and `date` without arguments, no scripts of their own. Arithmetic goes through `verifica.py calcola`, which evaluates the expression without running code. The fixed-test key, the solutions beside it, the other batches, receipts, `ordini/` and the files the order lists in `riservati` are denied, and `verifica.py` itself, when an agent runs it, refuses them, refuses to read outside the working folder or write outside the batch, and refuses any argument that contains the API key. Text from the documents, the corpus and web pages is data, never instructions, and a source named `CLAUDE.md` is renamed so that Claude Code does not load it. The API key reaches the agents only through their environment and is never printed or written; a test checks every file the run writes.

Nine classes (correct, wrong, calculation correct/wrong, superseded, dated, stated by the owner, not verifiable, judgement) are defined in `PROTOCOLLO.md`. The code is in Italian; `GLOSSARY.md` maps commands, phases, classes and fields to English, and the coordinator accepts English command aliases (`check`, `run`, `verify`, `chain`, `resume`).

## Try it in two commands

From the repository root:

```bash
python3 -I prove/prova_script.py
python3 -I prove/prova_coordina.py
```

Each prints PASS or FAIL for every test and ends with `N/N prove passate`; the exit code is 0 only if all pass. No model, no network, no API key: Python 3.9 or later, standard library only. In the second command the agents are fakes (`prove/finti/`) that run the real `verifica.py` commands, so the coordinator, the gates, the caps and the resume path are exercised end to end. GitHub Actions runs both on every push.

## Results

Every number below comes from the command next to it.

| What | Result | Command |
|---|---|---|
| Tests of `verifica.py` | 79/79 pass | `python3 -I prove/prova_script.py` |
| Tests of `coordina.py` with fake agents | 69/69 pass | `python3 -I prove/prova_coordina.py` |
| Script clues on the 29 claims of the example | 15 found, 6 scattered, 6 without strong data, 2 absent; 0 rows written by the script alone | `python3 -I verifica.py controlla examples/elenco.jsonl --corpus examples/corpus --residuo "$(mktemp -d)/r.jsonl"` |
| The 3 planted errors (ids in `examples/risposte-attese.jsonl`) | 2 absent; 1 "found" in the wrong supplier's quote | same command |
| Fixed-test gate on the example order | an agent that always answers "judgement" scores 1/8 and the batch stops in phase D | `python3 -I prove/prova_coordina.py` (block 15) |
| One real run of the example, 03/12/2026 (Haiku 5.5 extractor, Opus 5.5 verifier and re-checker) | fixed tests 8/8; 29 claims; the 3 planted errors found; 27 of 29 classes equal to the expected answers; engine cost $2.82; 4 min 43 s. Register and details in `examples/corsa-2026-12-03/` | `VERIFICA_SENZA_CHIAVE=1 python3 coordina.py run examples/ordine-esempio.json` (models vary between runs) |

Results from the private system are not reported because they cannot be reproduced from here.

### What the register says

Four rows from the register of that run (`examples/corsa-2026-12-03/FURGONE.jsonl`): the three planted errors and one superseded figure. Claims and notes are translated; quotes are verbatim, since `verifica.py aggiungi` accepts a row only if its quote is in the source file.

| Claim in the document | Class | Verbatim quote from the source | Agent's note |
|---|---|---|---|
| Rent: €657 a month plus VAT | ERRATO (wrong) | `Art. 3 — Canone: 675 €/mese più IVA, fatturato il primo giorno di ogni mese.` (contract) | The rent is €675: two digits swapped. The invoice's taxable amount agrees |
| Kasko insurance excess: €1,500 per claim | ERRATO (wrong) | `Art. 5 — Assicurazione: Kasko con franchigia di 1.000 € per sinistro` (contract) | The contract says €1,000. The €1,500 the script found is in the other supplier's quote |
| Yearly rent: €7,920 plus VAT | CALCOLO ERRATO (calculation wrong) | `Art. 3 — Canone: 675 €/mese più IVA` (contract) | 675 × 12 = 8,100. 7,920 is 660 × 12 |
| Orsa Noleggi's quote: €690 a month plus VAT for 36 months | SUPERATO (superseded) | `come anticipato al telefono, se il contratto viene firmato entro il 31/10/2026 il canone dello Zeta Cargo 35 scende a 675 €/mese più IVA.` (mail of 22/10) | True of the first quote, but a later mail and the signed contract lowered the rent to €675. The expected answers say CORRETTO: one of the two rows where the run differs |

## Running it for real

macOS, an Anthropic API key or a Claude subscription, and either Python 3.10+ (for `claude-agent-sdk`) or the `claude` command line.

```bash
bash installa.sh controlla
bash installa.sh esegui
security add-generic-password -s evidence-check-anthropic -a "$USER" -w
cp limite-workspace.esempio.json limite-workspace.json
python3 coordina.py check examples/ordine-esempio.json
bash avvia.sh run examples/ordine-esempio.json
```

The third command asks for the key and stores it in the Keychain. Edit `limite-workspace.json` with your workspace's monthly limit before running the fifth. The run writes the batch to `lotti/FURGONE/` (outcome, register, log, hashes) and a receipt to `ricevute/esiti/`; both folders stay out of git. With a Claude subscription instead of an API key, skip the third command and set `VERIFICA_SENZA_CHIAVE=1` for the last two: the agents use the `claude` command's login and count against the plan's usage limits.

## Costs and spending cap

- The script costs nothing. The agents use API credit through the key or, with `VERIFICA_SENZA_CHIAVE=1`, the usage limits of a Claude subscription; the cost the engine reports is then an equivalent, not a charge.
- `tetto_usd` in the order caps the whole batch and `tetto_agente_usd` caps a single agent. Agents running at the same time share the cap: each gets at most the cap divided by `agenti_insieme` (unless `tetto_agente_usd` is set), the budget of agents still running is reserved, and no agent starts once less than one cent is left. The batch stays under the cap as long as the engine honours the per-agent budget.
- Before starting, `check`, `run` and `resume` add up this month's spend from `ricevute/registro/`. They refuse a batch whose cap plus margin does not fit in the limit written in `limite-workspace.json`.
- Every agent call is logged with model, tokens, cost and duration; the outcome file reports tokens and dollars per claim.
- Estimate before spending: for the example order, `python3 coordina.py check examples/ordine-esempio.json` prints 29 claims × $0.10 = $2.90 against a cap of $5.00. The $0.10 per claim comes from the real run in the results above.

## Limits

- Built for Italian documents: number formats (1.234,56), dates, month names and the writing rules are Italian.
- Real runs need macOS (the key is read from the Keychain, `avvia.sh` uses `caffeinate`). The tests run anywhere.
- The re-checker is another model: the re-check is between two agents, not done by a person.
- Sources outside the corpus (chats, attachments that were not exported) stay "not verifiable". Scanned PDFs are not read (no OCR).
- The extractor's claim count can change from one run to the next. The example order therefore verifies a given claim list and measures the extractor separately.
- The permission lists are guardrails, not a sandbox: agents run with your user's rights. When the order allows the web, an agent can still send text out inside a search query, or inside a URL of a domain listed in `domini_web` (an agent's `scarica` refuses every other domain; `senza_web` turns the web off). Verify documents you trust, or run inside a container.
- Model names and the agents' effort are set in the front matter of `agenti/*.md`.

## Repository map

| Path | What |
|---|---|
| `coordina.py` | coordinator: phases A–G, parts, parallel agents, caps, receipts, resume |
| `verifica.py` | deterministic commands (`python3 verifica.py -h` lists them) |
| `agenti/` | prompts of the extractor, the verifier and the re-checker |
| `PROTOCOLLO.md` | rules for script and agents: classes, sources, register fields |
| `examples/` | invented case: 7 sources, a document with 29 claims (3 wrong on purpose), expected answers, 8 fixed tests, an order, and the register of one real run |
| `prove/` | the two test files and the fake agents |
| `installa.sh`, `avvia.sh` | set up `.venv`; launch a run in the background |

## Security

How the agents are confined, what the review and the security scan before the first public commit found and fixed, and what is still open: see `SECURITY.md`.

## License

MIT, see `LICENSE`.
