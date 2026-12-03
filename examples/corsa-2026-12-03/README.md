# One real run of the example (03/12/2026)

`FURGONE.jsonl` is the final register of one run of `examples/ordine-esempio.json` with real models: extractor Haiku 5.5, verifier and re-checker Opus 5.5, engine `claude -p` with a Claude subscription login (`VERIFICA_SENZA_CHIAVE=1`).

| What | Result |
|---|---|
| fixed tests | 8/8 |
| claims verified | 29 |
| errors found | 3 of 27 verifiable (11,1%): the three planted ones, each with the right source and the right value in the note |
| classes equal to `examples/risposte-attese.jsonl` | 27 of 29 |
| classes changed by the re-checker | 0 in the first 5 rows, 0 in a sample of 17 |
| cost reported by the engine | $2.82 for 7 agents (an equivalent on a subscription, not a charge) |
| time | 4 min 43 s |

The two differences: `FURGONE-003` (the first quote's 690 €/month) was classed SUPERATO, because a later mail lowered it to 675 €; `FURGONE-027` (the VAT of the invoice) was classed CALCOLO CORRETTO instead of CORRETTO, a reading the expected answers allow in their note.

Models do not give the same answer twice, so a new run can differ. To check this register: `python3 -I prove/prova_script.py` (its example tests re-read it against the corpus); to make a new one, see "Running it for real" in the main README.
