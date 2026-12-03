# Security

evidence-check hands untrusted text to LLM agents that can run commands: the document under check, the sources in the corpus and, when the order allows the web, the pages an agent fetches. Any of them can carry instructions written for the agent (prompt injection). This page explains how the code is defended, how it was reviewed before the first public commit, and what is still open.

## Threat model

- **Untrusted:** the document, every corpus file, web pages and search results, and everything an agent writes.
- **Trusted:** the person running the tool, the order file, `coordina.py`, `verifica.py` and the prompts in `agenti/`.
- **Protected:** the API key, files outside the working folder, the fixed-test answers, the spending cap, and the register itself: every row must point to a quote that really is in the source it names.

## Defences

There are three layers, so a hijacked agent hits more than one wall.

**1. What the engine lets an agent do** (`lancia_agente` in `coordina.py`)
- Read only inside the working folder (`Read(./**)`). Grep and Glob are not granted, and `~/.claude`, `~/.ssh`, `~/.aws`, `~/.config` and `~/Library` are denied.
- With the file tools, write only the claim list of its own batch.
- From the shell, run only `date` without arguments and six `verifica.py` commands: `aggiungi`, `correggi`, `registro`, `conta`, `scarica`, `calcola`. It cannot run scripts of its own, `curl`, `git` or `rm`, and WebFetch is denied.
- The following are denied in any letter case:
  - the fixed-test key and its solutions;
  - the other batches;
  - orders and receipts;
  - the coordinator's state files;
  - the files the order lists in `riservati`.
- Agents load project settings only, so the user's own hooks, settings and CLAUDE.md do not reach them. The `claude -p` engine gets a minimal environment and is not launched if it does not support `--setting-sources`.

**2. What `verifica.py` refuses when an agent runs it**
- Reads outside the working folder, writes outside the batch, and reserved paths. Paths are compared after case folding and Unicode normalisation.
- Any argument that contains the API key.
- In `scarica`:
  - anything but http and https;
  - non-public addresses, checked on the address actually connected to, also after a redirect (IPv6 prefixes that embed an IPv4 address, such as NAT64, are refused);
  - URLs over 500 characters and pages over 20 MB;
  - for an agent, any domain the order does not list in `domini_web`.

  Proxies from the environment are ignored.
- In `calcola`, anything but arithmetic. The expression is evaluated on its syntax tree (numbers, operators, `round`, `abs`, `min`, `max`), with limits on size and precision, and no code is run.
- `corpus` renames sources named like instruction files (`CLAUDE.md`, `AGENTS.md`, `.mcp.json` and similar) to `.txt`, and phase A stops the batch if one is found in the corpus.

**3. What the coordinator checks on the output**
- A register row is refused if its quote is not in the source file, and quotes and notes that contain masked data (IBANs, phone numbers, long identifiers) are refused.
- An id that is not in the claim list stops the batch in phase G.
- Text written by agents goes into the outcome file inside code spans, so it cannot render as a link or a remote image.
- Agents running at the same time share the spending cap: each gets a slice, and the budget of the agents still running is reserved.

The checks that run without a model are covered by the tests in `prove/` (79 for `verifica.py`, 69 for `coordina.py` with fake agents). The engine-side rules were exercised with real agents in the example run of 3 December 2026 (the register is in `examples/corsa-2026-12-03/`): 7 agents, no permission or engine errors.

## How it was reviewed

All of this happened before the first public commit. The intermediate versions were never published, because some of them still had the holes listed below.

- **A security review** by a reviewer agent, then six rounds of an automated security check run at each commit. Together they found, among other things, these holes, all closed:
  - agents could write and run their own Python scripts;
  - agents could call every `verifica.py` command, including one that copied any file into the batch;
  - reads were unlimited, and writes covered the coordinator's state files, which made it possible to get around the spending cap on resume;
  - `scarica` accepted `file://` and private addresses.
- **A code review** at medium level and a Python review. Their findings were fixed, or are listed below.
- **A Claude Security scan** of the whole repository at medium effort (43 researchers, every candidate challenged by a panel of verifiers). It reported 6 findings, all fixed in the first public commit:

| # | Severity | Finding | Fix |
|---|---|---|---|
| F1 | medium | The API key in the agent's environment could leave through shell expansion in the arguments of an allowed command | `verifica.py` refuses any argument that contains the key; the `claude -p` engine gets only the variables it needs |
| F2 | medium | Grep and Glob had no path limit, so an agent steered by a source could read `~/.ssh` and send it out with `scarica` | Grep and Glob removed; home folders with secrets denied; for agents, `scarica` works only with `domini_web` |
| F3 | medium | Agent-written text was pasted into the Markdown outcome, where a remote image could leak data even with the web off | agent text goes inside code spans; ids with the wrong format are refused |
| F4 | medium | A source named `CLAUDE.md` became project instructions for the agents | renamed on import; phase A stops the batch if one is found |
| F5 | low | IPv6 addresses that embed an IPv4 address passed the "public address" check | refused |
| F6 | low | Reserved paths with accented letters could be bypassed with a decomposed accent | paths compared after normalisation |

- **A simplicity and correctness audit** with 16 findings. The fixes:
  - the shared spending cap, which used to give every parallel agent the whole remaining budget;
  - ids outside the claim list, which used to enter the counts and now stop the batch;
  - short quotes, now checked against the source from 3 characters;
  - quotes and notes with masked data, now refused;
  - a 4-hour limit per agent with the SDK;
  - receipts and the monthly limit file, now denied to agents.
- **One real run** of the example with real agents (results in the README), to check that the permissions hold outside the tests.

## Known limits

- **The permission lists are not a sandbox.** Agents run with the rights of the user who starts them. For documents you do not trust, run the tool inside a container or a virtual machine.
- **The web can still leak data.** With the web on, an agent can still send text out inside a search query, or inside a URL of a domain listed in `domini_web`. `senza_web` in the order turns the web off.
- **The API-key path was not run with real agents.** The real run used the subscription login (`VERIFICA_SENZA_CHIAVE=1`). Key handling is tested only with fake agents, including a check that no file written during a run contains the key.
- **Not every lead was followed.** The Claude Security scan noted 29 places, mostly in `coordina.py` and `verifica.py`, as possible flaws without sending a follow-up researcher to them. A second, narrower scan of those two files would be the next step.
- **Known bugs, not security issues:**
  - a batch interrupted abruptly, or stopped in phase G, cannot be resumed and has to be rerun under a new name;
  - the SDK's cost is lost if it crashes before its final message;
  - the other extractors keep running when one fails;
  - Python 3.9 is not in the CI matrix.

## Reporting a problem

Report a vulnerability privately: open the repository's **Security** tab and choose **Report a vulnerability**. Please do not open a public issue for something that can be exploited. Bugs that are not security issues can go in a normal issue. Only the latest commit on `main` is maintained.
