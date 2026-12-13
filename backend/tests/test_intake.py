import json
from types import SimpleNamespace

from nexus.intake import understand, understand_rules, validate

FEES = "I can't pay my hostel fees this month and I'm so stressed about exams that I haven't slept properly in a week."
VISA = "My visa extension needs an enrolment letter from the university and the FRRO deadline is in two weeks."
EXAM = "I have a hearing impairment and need a note-taker and a front seat for my practical exams starting on Monday."


class FakeClient:
    def __init__(self, text):
        self.messages = SimpleNamespace(create=lambda **kw: SimpleNamespace(content=[SimpleNamespace(type="text", text=text)]))


def test_rules_route_the_three_demo_examples():
    assert [r["dept"] for r in understand_rules(FEES)["route"]] == ["fin", "cou"]
    assert understand_rules(VISA)["route"][0]["dept"] == "int"
    assert understand_rules(EXAM)["route"][0]["dept"] == "dis"
    assert understand_rules(FEES)["urgency"] == 3


def test_safety_signal_forces_critical_and_counselling_first_in_any_engine():
    text = "I want to die and I can't pay my fees"
    r = understand(text)
    assert r["safety"] and r["urgency"] == 4 and r["route"][0]["dept"] == "cou"
    assert r["emergency"]["emergency"] == "112" and r["emergency"]["tele_manas"] == "14416"
    # even if a model under-rates it
    llm = json.dumps({"category": "Fees", "urgency": 1, "summary": "s", "needs": ["fees"], "route": [{"dept": "fin", "why": "fees"}], "safety": False, "first_step": "x"})
    r2 = understand(text, FakeClient(llm))
    assert r2["urgency"] == 4 and r2["safety"] and r2["route"][0]["dept"] == "cou"


def test_llm_answer_is_used_when_valid():
    llm = 'Sure!\n```json\n' + json.dumps({"category": "Fees and wellbeing", "urgency": 3, "summary": "Student cannot pay fees.", "needs": ["fee deferral"],
                                         "route": [{"dept": "fin", "why": "fees"}, {"dept": "cou", "why": "stress"}], "safety": False, "first_step": "Call student"}) + '\n```'
    r = understand(FEES, FakeClient(llm))
    assert r["engine"] == "claude" and [x["dept"] for x in r["route"]] == ["fin", "cou"]


def test_malformed_or_hostile_llm_output_falls_back_to_rules():
    for bad in ("not json at all", "{}", json.dumps({"route": [{"dept": "dos"}]}), json.dumps({"route": [{"dept": "made-up"}]})):
        assert understand(FEES, FakeClient(bad))["engine"] == "rules"


def test_llm_values_are_clamped():
    v = validate({"urgency": 99, "route": [{"dept": "fin", "why": "x" * 500}], "category": "c" * 200})
    assert v["urgency"] == 4 and len(v["route"][0]["why"]) == 140 and len(v["category"]) == 60


def test_no_key_means_rules(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert understand(VISA)["engine"] == "rules"
