"""claude_agent_sdk finto, solo per prove/prova_coordina.py: le stesse firme che usa coordina.py, nessun modello."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
import agente_finto  # noqa: E402

COSTO = 0.01


class ClaudeAgentOptions:
    CAMPI = {"system_prompt", "model", "allowed_tools", "disallowed_tools", "max_turns", "cwd", "env",
             "setting_sources", "max_budget_usd", "effort"}

    def __init__(self, **kw):
        ignoti = set(kw) - self.CAMPI
        if ignoti:
            raise TypeError("campi sconosciuti: %s" % ignoti)
        self.__dict__.update(kw)


class ResultMessage:
    def __init__(self, **kw):
        self.__dict__.update(kw)


async def query(prompt, options):
    testo = agente_finto.esegui(options.system_prompt, prompt, options.cwd, dict(options.__dict__))
    if testo == agente_finto.LIMITE:
        yield ResultMessage(subtype="success", is_error=True, total_cost_usd=COSTO, num_turns=1, session_id="finta",
                            result="API Error: 400 You have reached your specified workspace API usage limits.",
                            usage={"input_tokens": 100, "output_tokens": 10})
        return
    yield ResultMessage(subtype="success", is_error=False, result=testo, total_cost_usd=COSTO, num_turns=3, session_id="finta",
                        usage={"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 5000,
                               "cache_creation_input_tokens": 300})
