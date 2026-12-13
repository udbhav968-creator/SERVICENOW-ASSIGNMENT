"""Understand: turn a student's free-text message into a structured support request.

Two engines, same output shape:
  * rules   - deterministic keyword rules; always available, used as the fallback.
  * Claude  - optional; used when ANTHROPIC_API_KEY is set (or a client is injected).
The LLM output is validated; anything malformed falls back to the rules, so the
intake never fails just because a model call did.
"""
from __future__ import annotations

import json
import os
import re
from typing import Any

from .model import DEPARTMENTS as D, STALL_DAYS, URGENCY_LABEL

KEYWORDS = {
    "fin": ["fee", "fees", "scholarship", "pay", "money", "loan", "bursary", "fund", "afford"],
    "cou": ["stress", "stressed", "anxious", "anxiety", "sleep", "slept", "depressed", "lonely", "overwhelm", "panic", "sad", "pointless", "homesick", "low"],
    "adv": ["course", "class", "grade", "falling behind", "credit", "attendance", "advisor", "failed", "elective"],
    "reg": ["registration", "transcript", "hall ticket", "certificate", "marks card", "records", "enrolment"],
    "dis": ["disability", "impairment", "extra time", "reader", "note-taker", "scribe", "hearing", "visual", "dyslexia"],
    "hou": ["hostel room", "room", "leak", "roommate", "water", "hostel block"],
    "int": ["visa", "frro", "passport", "international", "permit"],
    "car": ["internship", "job", "placement", "cv", "resume", "career"],
}
CATEGORY = {"fin": "Fees and funding", "cou": "Wellbeing", "adv": "Academic progress", "reg": "Records and registration",
            "dis": "Exam accommodation", "hou": "Accommodation", "int": "Visa and immigration", "car": "Careers and internships"}
SAFETY_PHRASES = ["suicid", "kill myself", "end my life", "self harm", "self-harm", "hurt myself", "want to die", "no reason to live"]
URGENT_RE = re.compile(r"deadline|tomorrow|monday|this week|two weeks|evict|haven't slept|can't sleep|exam")
EMERGENCY = {"emergency": "112", "tele_manas": "14416"}


def has_safety_signal(text: str) -> bool:
    s = text.lower()
    return any(p in s for p in SAFETY_PHRASES)


def understand_rules(text: str) -> dict[str, Any]:
    s = text.lower()
    scored = [(d, sum(1 for w in ws if w in s)) for d, ws in KEYWORDS.items()]
    scored = sorted([x for x in scored if x[1]], key=lambda x: -x[1])
    route = [{"dept": d, "why": f"Mentions {D[d]['need'].lower()}"} for d, _ in (scored[:2] or [("adv", 1)])]
    safety = has_safety_signal(text)
    urgency = 4 if safety else 3 if URGENT_RE.search(s) else 2 if len(route) > 1 else 1
    if safety and route[0]["dept"] != "cou":
        route.insert(0, {"dept": "cou", "why": "Safety concern: counselling first"})
    first = (re.split(r"(?<=[.!?])\s", text.strip())[0] or text)[:160]
    category = (f"{CATEGORY[route[0]['dept']]} + {CATEGORY[route[1]['dept']].lower()}"
                if len(route) > 1 and route[0]["dept"] != route[1]["dept"] else CATEGORY[route[0]["dept"]])
    return {
        "category": category, "urgency": urgency, "summary": f"Student reports: {first}",
        "needs": [D[r["dept"]]["need"] for r in route], "route": route, "safety": safety,
        "first_step": "Duty counsellor contacts the student today." if safety
        else f"{D[route[0]['dept']]['name']} contacts the student within {STALL_DAYS[urgency]} day(s).",
        "engine": "rules",
    }


def validate(v: Any) -> dict[str, Any] | None:
    """Accept an LLM result only if it has a usable route; clamp everything else."""
    if not isinstance(v, dict):
        return None
    route = [r for r in (v.get("route") or []) if isinstance(r, dict) and r.get("dept") in D and r["dept"] != "dos"][:3]
    if not route:
        return None
    try:
        urgency = min(4, max(1, int(v.get("urgency", 2))))
    except (TypeError, ValueError):
        urgency = 2
    return {
        "category": str(v.get("category") or "General support")[:60], "urgency": urgency,
        "summary": str(v.get("summary") or "")[:300],
        "needs": [str(n) for n in (v.get("needs") or [])][:4],
        "route": [{"dept": r["dept"], "why": str(r.get("why", ""))[:140]} for r in route],
        "safety": bool(v.get("safety")), "first_step": str(v.get("first_step") or "")[:200], "engine": "claude",
    }


PROMPT = """You are the "Understand" layer of NEXUS, a university student-support system in India.
Read the student's message and return ONLY a JSON object with keys:
"category": short label, e.g. "Fees and wellbeing";
"urgency": integer 1-4 (1 low, 2 medium, 3 high: a near deadline or significant distress, 4 critical: any sign of risk to the student's safety);
"summary": one neutral sentence in the third person;
"needs": array of 1-4 short needs;
"route": array of 1-3 objects {{"dept": code, "why": short reason}}, ordered by who should act first. Codes: {codes};
"safety": true if there is any sign of self-harm or danger, else false;
"first_step": one sentence, the first concrete thing staff should do.
Student message:
\"\"\"{text}\"\"\""""


def _extract_json(raw: str) -> Any:
    m = re.search(r"\{.*\}", raw, re.S)
    return json.loads(m.group(0)) if m else None


def understand_llm(text: str, client: Any = None, model: str | None = None) -> dict[str, Any] | None:
    """Ask Claude. Returns None if no client/key is available or the answer is unusable."""
    if client is None:
        if not os.environ.get("ANTHROPIC_API_KEY"):
            return None
        try:
            import anthropic
            client = anthropic.Anthropic()
        except Exception:
            return None
    codes = "; ".join(f"{k} = {v['name']}" for k, v in D.items() if k != "dos")
    try:
        msg = client.messages.create(
            model=model or os.environ.get("NEXUS_MODEL", "claude-sonnet-5-5"), max_tokens=600,
            messages=[{"role": "user", "content": PROMPT.format(codes=codes, text=text)}])
        return validate(_extract_json("".join(b.text for b in msg.content if getattr(b, "type", "") == "text")))
    except Exception:
        return None


def understand(text: str, client: Any = None) -> dict[str, Any]:
    """Structured request for `text`. A safety signal always forces critical urgency, whichever engine ran."""
    result = understand_llm(text, client) or understand_rules(text)
    if has_safety_signal(text):
        result["safety"], result["urgency"] = True, 4
        if result["route"][0]["dept"] != "cou":
            result["route"].insert(0, {"dept": "cou", "why": "Safety concern: counselling first"})
    result["urgency_label"] = URGENCY_LABEL[result["urgency"]]
    if result["safety"]:
        result["emergency"] = EMERGENCY
    return result
