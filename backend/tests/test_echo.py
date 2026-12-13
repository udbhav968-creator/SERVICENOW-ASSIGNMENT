from nexus.echo import assess, detect, similarity, status
from nexus.model import Case, Event


def mk(events, u=2, words=True):
    return Case("C-T", "Test Student", "B.Sc", "Test", "adv", u, words, False, "yes",
                sorted([Event(*e) for e in events], key=lambda e: e.d))


def kinds(case, day=0, **kw):
    return [f.k for f in detect(case, day, **kw)]


LOOP = [(-9, "sub", "adv", "s", "x"), (-8, "ref", "cou", "f"), (-7, "ref", "fin", "f"), (-6, "ref", "adv", "f"),
        (-1, "ack", "adv", "f")]


def test_circular_referral_detected():
    assert "loop" in kinds(mk(LOOP))


def test_assigning_an_owner_clears_the_loop():
    c = mk(LOOP + [(-1, "esc", "dos", "f", "owner")])
    assert "loop" not in kinds(c)


def test_long_chain_without_a_loop():
    c = mk([(-9, "sub", "adv", "s", "x"), (-8, "ref", "cou", "f"), (-7, "ref", "fin", "f"), (-6, "ref", "reg", "f"), (-1, "ack", "reg", "f")])
    k = kinds(c)
    assert "chain" in k and "loop" not in k


def test_false_completion_only_when_nobody_helped():
    base = [(-5, "sub", "fin", "s", "x"), (-4, "ref", "adv", "f"), (-4, "done", "fin", "sys"), (-1, "ack", "adv", "f")]
    assert "close" in kinds(mk(base))
    assert "close" not in kinds(mk(base + [(-2, "sup", "adv", "f", "helped")]))


def test_stall_threshold_depends_on_urgency():
    ev = [(-2, "sub", "adv", "s", "x")]
    assert "stall" not in kinds(mk(ev, u=3))          # exactly at the 2-day limit
    assert "stall" in kinds(mk([(-3, "sub", "adv", "s", "x")], u=3))
    assert "stall" in kinds(mk([(-2, "sub", "adv", "s", "x")], u=4))   # critical: 1 day
    assert "stall" not in kinds(mk([(-4, "sub", "adv", "s", "x")], u=2))
    assert "stall" in kinds(mk([(-5, "sub", "adv", "s", "x")], u=2))


def test_score_boundaries_and_levels():
    a = assess(mk([(-5, "sub", "adv", "s", "x")], u=2), 0)      # stall weight 15+min(20,10)=25
    assert (a.score, a.level) == ("25" and 25, "risk")
    assert assess(mk([(-4, "sub", "adv", "s", "x")], u=2), 0).level == "ok"


def test_student_going_quiet_after_handoff():
    ev = [(-6, "sub", "adv", "s", "x"), (-4, "ref", "cou", "f"), (-3, "ack", "cou", "f")]
    assert "silent" in kinds(mk(ev, u=3))
    assert "silent" not in kinds(mk(ev + [(-1, "smsg", "cou", "s", "hello")], u=3))   # student replied
    # outreach resets the clock
    assert "silent" not in kinds(mk(ev + [(-1, "stf", "cou", "f", "called")], u=3))


def test_critical_cases_go_silent_faster():
    ev = [(-3, "sub", "adv", "s", "x"), (-2, "ref", "cou", "f")]
    assert "silent" in kinds(mk(ev, u=4)) and "silent" not in kinds(mk(ev, u=2))


def test_repeated_explanation_across_departments():
    m = "My hostel fees are unpaid and I cannot sleep because exams are close"
    c = mk([(-6, "sub", "adv", "s", m), (-5, "ref", "cou", "f"), (-4, "smsg", "cou", "s", m + " please help")])
    assert "retell" in kinds(c)
    same_dept = mk([(-6, "sub", "adv", "s", m), (-4, "smsg", "adv", "s", m)])
    assert "retell" not in kinds(same_dept)
    shared = mk([(-6, "sub", "adv", "s", m), (-5, "ref", "cou", "f"), (-4, "smsg", "cou", "s", m), (-3, "ctx", "cou", "sys", "shared")])
    assert "retell" not in kinds(shared)


def test_help_did_not_work():
    ev = [(-8, "sub", "hou", "s", "leak"), (-6, "sup", "hou", "f", "repaired"), (-4, "vsent", "hou", "sys"), (-2, "vno", "hou", "s", "nobody came")]
    c = mk(ev)
    assert status(c, 0) == "open" and "vno" in kinds(c)
    assert "vno" not in kinds(mk(ev + [(-1, "esc", "dos", "f", "owner")]))


def test_unverified_help_and_unanswered_checkin():
    assert "unver" in kinds(mk([(-4, "sub", "fin", "s", "x"), (-3, "sup", "fin", "f", "paid")]))
    assert "unver" not in kinds(mk([(-4, "sub", "fin", "s", "x"), (-1, "sup", "fin", "f", "paid")]))
    assert "unver" in kinds(mk([(-9, "sub", "fin", "s", "x"), (-8, "sup", "fin", "f", "paid"), (-6, "vsent", "fin", "sys")]))


def test_resolved_journeys_have_no_findings():
    c = mk(LOOP + [(-1, "sup", "adv", "f", "fixed"), (0, "vyes", "adv", "s", "yes")])
    assert status(c, 0) == "resolved" and detect(c, 0) == []
    assert assess(c, 0).level == "resolved"


def test_future_events_are_invisible():
    c = mk([(-1, "sub", "adv", "s", "x"), (3, "sup", "adv", "f", "later")])
    assert status(c, 0) == "open" and status(c, 3) == "verifying"


def test_false_positive_feedback_suppresses_a_detector():
    c = mk(LOOP)
    assert "loop" in kinds(c) and "loop" not in kinds(c, suppressed=frozenset({"loop"}))
    assert assess(c, 0, frozenset({"loop"})).score < assess(c, 0).score


def test_similarity_bounds():
    assert similarity("fees unpaid exams close", "fees unpaid exams close") == 1.0
    assert similarity("visa letter", "hostel leak") == 0.0 and similarity("", "x") == 0.0


def test_score_is_capped_at_100():
    seed = __import__("json").loads(open(__file__.replace("test_echo.py", "fixtures/state_day0.json")).read())
    assert max(assess(Case.from_dict(c), 0).score for c in seed["cases"]) == 100


# ---------- v2 detectors ----------

def test_journey_drifting_without_any_support():
    # medium urgency: new department every 3 days, never stalls, never loops, only 2 referrals
    ev = [(-15, "sub", "adv", "s", "x"), (-12, "ref", "reg", "f"), (-11, "ack", "reg", "f"), (-8, "ref", "fin", "f"),
          (-7, "ack", "fin", "f"), (-3, "stf", "fin", "f", "form sent"), (-1, "smsg", "fin", "s", "sent it")]
    k = kinds(mk(ev, u=2))
    assert k == ["drift"], k
    assert "drift" not in kinds(mk(ev + [(-1, "sup", "fin", "f", "paid")], u=2))
    assert "drift" not in kinds(mk(ev + [(-1, "esc", "dos", "f", "owner")], u=2))   # owned


def test_drift_limit_depends_on_urgency():
    ev = [(-4, "sub", "cou", "s", "x"), (-1, "ack", "cou", "f")]
    assert "drift" in kinds(mk(ev, u=4)) and "drift" not in kinds(mk(ev, u=3))


def test_quiet_but_sounded_resolved_is_a_soft_flag():
    ev = [(-8, "sub", "adv", "s", "need a transcript"), (-6, "smsg", "adv", "s", "Thanks, the registrar link worked"),
          (-5, "ref", "reg", "f"), (-4, "ack", "reg", "f")]
    a = assess(mk(ev), 0)
    assert "quiet" in a.kinds() and "silent" not in a.kinds() and a.level == "ok"
    from nexus.orchestrate import next_best_action
    assert next_best_action(a, [a], 0)["key"] == "ver"


def test_student_saying_they_are_fine_resolves_without_support():
    c = mk([(-5, "sub", "adv", "s", "x"), (-1, "vsent", "adv", "sys"), (0, "vyes", "adv", "s", "all good")])
    assert status(c, 0) == "resolved" and assess(c, 0).level == "resolved"
    assert status(mk([(-5, "sub", "adv", "s", "x"), (0, "vno", "adv", "s", "no")]), 0) == "open"


def test_hinglish_retelling_is_recognised():
    a = "Meri hostel fees nahi bhari, neend nahi aati, exams paas hai"
    b = "Hostel fees unpaid and I can't sleep, exams are near"
    assert similarity(a, b) >= 0.3
    c = mk([(-6, "sub", "adv", "s", a), (-5, "ref", "fin", "f"), (-4, "smsg", "fin", "s", b)])
    assert "retell" in kinds(c)


def test_a_students_no_always_reaches_a_case_manager():
    # low urgency, fresh case, nothing else wrong: score alone would only be 'risk'
    c = mk([(-1, "sub", "car", "s", "need an NOC"), (0, "vno", "car", "s", "No, I still need help")], u=1)
    a = assess(c, 0)
    assert a.kinds() == ["vno"] and a.score < 60 and a.level == "failing"
    assert assess(c, 0, frozenset({"vno"})).level != "failing"     # a human can still overrule it
