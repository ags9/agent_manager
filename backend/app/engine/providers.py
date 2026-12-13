"""Model providers behind one call. A connection names the provider; an agent names the connection.

stub              no key, no network: a deterministic writer so every workflow runs and tests anywhere. It says it is a stub.
anthropic         the Messages API.
openai_compatible any /v1/chat/completions endpoint (OpenAI, Azure through a gateway, local servers).
"""
import re
from dataclasses import dataclass

import httpx

from app.models import ModelConnection


@dataclass
class Completion:
    text: str
    tokens_in: int
    tokens_out: int
    model: str


from app.vault import unseal  # noqa: E402


class ProviderError(Exception):
    pass


def _estimate(text: str) -> int:
    return max(1, len(text) // 4)


def _title(context: dict) -> str:
    inputs = context.get("inputs", {})
    for k in ("ticket_title", "title", "summary", "name"):
        if inputs.get(k):
            return str(inputs[k]).strip().rstrip(".")
    return "the requested change"


_RUNBOOKS = {"disk": "free-disk-space", "queue": "drain-and-restart-queue-worker", "memory": "restart-service-gracefully", "certificate": "renew-certificate", "timeout": "restart-service-gracefully", "connection pool": "recycle-connection-pool"}


def _stub(task: str, instructions: str, prompt: str, context: dict) -> str:
    title = _title(context)
    body = str(context.get("inputs", {}).get("ticket_body", "")).strip()
    note = ""
    for out in (context.get("steps") or {}).values():
        if isinstance(out, dict) and out.get("note"):
            note = str(out["note"])
    if "spec" in task:
        lines = [
            f"# Specification: {title}", "",
            "## Background", body or "No description was given on the ticket.", "",
            "## Behavior",
            f"1. The system supports: {title.lower()}.",
            "2. Invalid input is refused with a message that says what to correct.",
            "3. Every change is recorded with who made it and when.", "",
            "## Acceptance criteria",
            f"- Given a signed-in user, when they use the feature, then {title.lower()} works as described.",
            "- Given invalid input, then nothing is saved and the reason is shown.",
            "- Automated tests cover the behavior above.", "",
            "## Out of scope", "- Changes to permissions or data retention.",
        ]
        if note:
            lines += ["", "## Revised after review", f"- Addressed: {note}"]
        return "\n".join(lines) + "\n\n_(written by the stub model — connect a real model for real specifications)_"
    if "review" in task:
        verdict = "No blocking findings."
        return "\n".join([
            f"## Review: {title}", "",
            f"**Verdict:** {verdict}", "",
            "- The change follows the specification's behavior section.",
            "- Tests exist for the acceptance criteria.",
            "- No change touches authentication, permissions or the data model.", "",
            "_(written by the stub model)_",
        ])
    inputs = context.get("inputs", {})
    if "triage" in task:
        severity, summary = str(inputs.get("severity", "")).lower(), str(inputs.get("summary", ""))
        known = next((k for k, rb in _RUNBOOKS.items() if k in summary.lower()), None)
        if note:
            verdict, why = "needs an engineer", f"Revised after the reviewer's note: {note}"
        elif severity in ("info", "low") or "test" in summary.lower():
            verdict, why = "noise", "Low severity, and nothing in the alert shows users are affected."
        elif known:
            verdict, why = "known issue", f"This matches a known pattern ('{known}'). Runbook: {_RUNBOOKS[known]}."
        else:
            verdict, why = "needs an engineer", "This does not match a known pattern and no runbook covers it."
        return "\n".join([f"VERDICT: {verdict}", "", f"Service: {inputs.get('service') or 'not given'}", f"Severity: {inputs.get('severity') or 'not given'}", f"Alert: {summary or 'no summary'}", "", why, "",
                          "_(triaged by the stub model — connect a real model for real triage)_"])
    if "remediation" in task or "diagnose" in task:
        summary = str(inputs.get("summary") or "")
        known = next((k for k in _RUNBOOKS if k in summary.lower()), None)
        failing = next((str(o.get("text")) for o in (context.get("steps") or {}).values() if isinstance(o, dict) and o.get("action") == "http.check"), "")
        return "\n".join([f"## Proposed action: {summary or failing or title}", "", f"Probable cause: {'see the known pattern ' + repr(known) if known else 'not established from the alert alone'}.", "",
                          f"Runbook: {_RUNBOOKS.get(known, 'none on file — an engineer should look')}", "", "Steps:", "1. Confirm the symptom on the affected service.", "2. Run the runbook above.", "3. Check the service's health again.", "",
                          "Risk: the runbook restarts or resizes nothing outside the named service.", "", "_(written by the stub model)_"])
    if "summary" in task or "handover" in task:
        digest = next((str(o.get("text")) for o in (context.get("steps") or {}).values() if isinstance(o, dict) and "by_status" in o), "")
        if digest:
            return "\n".join(["# Shift handover", "", digest, "", "## For the next shift", "- Clear the decisions that are waiting first.", "- Look at any failed run above before it repeats.", "", "_(written by the stub model)_"])
        return "\n".join([f"## Incident summary: {inputs.get('summary') or title}", "", f"Service: {inputs.get('service') or 'not given'} · Severity: {inputs.get('severity') or 'not given'}", "",
                          "What happened: the alert was triaged, a known runbook was approved and run, and the service checked healthy afterwards.", "", "Follow-up: none required.", "", "_(written by the stub model)_"])
    words = re.sub(r"\s+", " ", prompt).strip()
    return f"{words[:400]}\n\n_(echoed by the stub model for task '{task}')_"


def complete(conn: ModelConnection | None, task: str, instructions: str, prompt: str, context: dict) -> Completion:
    provider = conn.provider if conn else "stub"
    if provider == "stub":
        text = _stub(task, instructions, prompt, context)
        return Completion(text, _estimate(instructions + prompt), _estimate(text), "stub")
    key = unseal(conn.api_key)
    if not key:
        raise ProviderError(f"The connection '{conn.name}' has no key.")
    try:
        if provider == "anthropic":
            r = httpx.post((conn.base_url or "https://api.anthropic.com").rstrip("/") + "/v1/messages", timeout=120,
                           headers={"x-api-key": key, "anthropic-version": "2023-06-01"},
                           json={"model": conn.model, "max_tokens": 4000, "system": instructions or "You are a careful assistant.",
                                 "messages": [{"role": "user", "content": prompt}]})
            r.raise_for_status()
            d = r.json()
            text = "".join(b.get("text", "") for b in d.get("content", []) if b.get("type") == "text")
            u = d.get("usage", {})
            return Completion(text, u.get("input_tokens", _estimate(prompt)), u.get("output_tokens", _estimate(text)), conn.model)
        if provider == "openai_compatible":
            r = httpx.post(conn.base_url.rstrip("/") + "/v1/chat/completions", timeout=120,
                           headers={"authorization": f"Bearer {key}"},
                           json={"model": conn.model, "messages": [{"role": "system", "content": instructions or "You are a careful assistant."},
                                                                    {"role": "user", "content": prompt}]})
            r.raise_for_status()
            d = r.json()
            text = d["choices"][0]["message"]["content"] or ""
            u = d.get("usage", {})
            return Completion(text, u.get("prompt_tokens", _estimate(prompt)), u.get("completion_tokens", _estimate(text)), conn.model)
    except httpx.HTTPStatusError as e:
        raise ProviderError(f"The model door answered {e.response.status_code}: {e.response.text[:300]}")
    except httpx.HTTPError as e:
        raise ProviderError(f"The model door could not be reached: {e}")
    raise ProviderError(f"Unknown provider '{provider}'.")


def cost(conn: ModelConnection | None, c: Completion) -> float:
    if not conn:
        return 0.0
    return round(c.tokens_in / 1000 * conn.usd_per_1k_input + c.tokens_out / 1000 * conn.usd_per_1k_output, 6)
