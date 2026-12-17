import pytest
from fastapi.testclient import TestClient

from sentinel import store
from sentinel.api import create_app
from sentinel.entity_graph import label_free_score
from sentinel.evidence import build_evidence, fact_list, score_breakdown, template_narrative
from sentinel.explain_llm import build_prompt, explain, validate

V = {"cluster_id": "acct_ringA_3", "size": 6, "density": 1.0, "avg_shared_types": 2.0, "risk_score": 75.1,
     "accounts": [f"acct_ringA_{i}" for i in range(6)], "transactions": 6, "amount_minor": 14000,
     "shared_identifier_counts": {"device": 1, "ip": 1, "email": 0},
     "shared_identifiers": {"device": ["dev_ringA"], "ip": ["198.51.100.7"], "email": []},
     "threshold": 60.0, "span_seconds": 12.4,
     "members": [{"account": f"acct_ringA_{i}", "payments": 1, "amount_minor": 2000, "devices": ["dev_ringA"],
                  "ips": ["198.51.100.7"], "emails": 1} for i in range(6)]}
GOOD = ("6 accounts [F1] are linked through 1 shared device [F6] and 1 shared IP address [F7]. "
        "They made 6 payments [F4] totalling $140.00 [F5]. The risk score is 75.1 [F9], above the "
        "review threshold of 60 [F11].")


def test_prompt_contains_no_identifiers():
    p = build_prompt(fact_list(V))
    for secret in ("198.51.100.7", "dev_ringA", "acct_ringA_3"):
        assert secret not in p
    assert "F1 | Accounts in the linked group | 6" in p


def test_cited_grounded_text_is_accepted():
    ok, why = validate(GOOD, fact_list(V))
    assert ok, why


@pytest.mark.parametrize("bad,needle", [
    ("6 accounts share a device.", "without a citation"),
    ("6 accounts [F1] made 9 payments [F4].", "number 9"),
    ("6 accounts [F99] share a device.", "unknown citation"),
    ("They made 6 payments [F4] totalling $140.00.", "number 140.00"),
    ("They made 6 payments. Total was $140.00 [F5].", "without a citation"),
    ("Traffic came from 198.51.100.7 across 6 accounts [F1].", "identifier"),
    ("Contact acct_ringA_1 about 6 accounts [F1].", "identifier"),
    ("I recommend blocking these 6 accounts [F1].", "forbidden phrase: recommend"),
    ("This is definitely a ring of 6 accounts [F1].", "forbidden phrase: definitely"),
    ("Seven accounts [F1] share a device.", "number word 'seven'"),
    ("", "empty"),
])
def test_ungrounded_text_is_rejected(bad, needle):
    ok, why = validate(bad, fact_list(V))
    assert not ok and any(needle in r for r in why), why


def test_number_must_match_a_fact_cited_in_the_same_sentence():
    # 140.00 is a real fact (F5) but this sentence cites only F4, so the number is not backed here
    ok, why = validate("They made 6 payments [F4] totalling $140.00.", fact_list(V))
    assert not ok


def test_template_narrative_always_passes_its_own_validator():
    variants = [V,
                {**V, "threshold": None, "span_seconds": None},
                {**V, "size": 3, "shared_identifier_counts": {"device": 2, "ip": 2, "email": 1}},
                {**V, "shared_identifier_counts": {"device": 0, "ip": 1, "email": 0}}]
    for v in variants:
        text = template_narrative(v)
        ok, why = validate(text, fact_list(v))
        assert ok, (text, why)


@pytest.mark.parametrize("size,density,avg", [(3, 1.0, 2.0), (6, 1.0, 2.0), (12, 0.6, 3.0), (4, 0.5, 2.5)])
def test_score_breakdown_adds_up_to_the_score(size, density, avg):
    v = {"size": size, "density": density, "avg_shared_types": avg,
         "risk_score": label_free_score(size, density, avg)}
    b = score_breakdown(v)
    assert abs(sum(r["points"] for r in b["rows"]) - b["total"]) <= 0.15
    assert all(0 <= r["points"] <= r["max"] + 1e-9 for r in b["rows"])


def test_evidence_lists_what_approval_will_do():
    e = build_evidence(V)
    assert e["will_add"] == ["198.51.100.7"] and len(e["members"]) == 6
    assert any("threshold" in line for line in e["how_caught"])
    assert [f["id"] for f in e["facts"]][:3] == ["F1", "F2", "F3"]


def test_rejected_output_falls_back_to_cited_template():
    out = explain(V, lambda p: "There were 9 payments.", template_narrative)
    assert out["source"] == "template" and out["text"] == template_narrative(V)
    assert out["reasons"]


def test_llm_error_and_missing_llm_fall_back():
    def boom(_):
        raise TimeoutError("slow")
    assert explain(V, boom, template_narrative)["reasons"] == ["LLM error: TimeoutError"]
    assert explain(V, None, template_narrative)["source"] == "template"


def make_client(tmp_path, llm=None):
    db = str(tmp_path / "t.db")
    store.upsert_verdict(store.connect(db), V)
    return TestClient(create_app(db, lambda k, ips: [], llm=llm))


def test_evidence_endpoint_needs_no_model(tmp_path):
    client = make_client(tmp_path, llm=None)
    e = client.get(f"/api/clusters/{V['cluster_id']}/evidence").json()
    assert e["breakdown"]["total"] == 75.1 and e["will_add"] == ["198.51.100.7"]
    assert client.get("/api/clusters/nope/evidence").status_code == 404
    card = client.get("/api/clusters").json()[0]
    assert "headline" in card and "explanation" not in card


def test_explain_endpoint_calls_model_once_and_returns_citations(tmp_path):
    calls = []

    def fake(prompt):
        calls.append(prompt)
        return GOOD

    client = make_client(tmp_path, llm=fake)
    key = V["cluster_id"]
    first = client.post(f"/api/clusters/{key}/explain").json()
    second = client.post(f"/api/clusters/{key}/explain").json()
    assert first["source"] == "llm" and len(calls) == 1 and second["text"] == first["text"]
    assert first["citations"] == ["F1", "F11", "F4", "F5", "F6", "F7", "F9"]


def test_explain_endpoint_without_model_gives_cited_template(tmp_path):
    out = make_client(tmp_path).post(f"/api/clusters/{V['cluster_id']}/explain").json()
    assert out["source"] == "template" and out["reasons"] == ["no LLM configured"] and out["citations"]


def test_provider_selection_and_default_models(monkeypatch):
    from sentinel import explain_llm as m
    for k in ("LLM_PROVIDER", "LLM_MODEL", "GEMINI_API_KEY", "GROQ_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    assert m.provider() == "" and m.default_llm() is None and m.model_name() == "none"
    monkeypatch.setenv("GROQ_API_KEY", "gsk_x")
    assert m.provider() == "groq"
    monkeypatch.setenv("GEMINI_API_KEY", "g_x")
    assert m.provider() == "gemini"
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    assert m.provider() == "groq"
    monkeypatch.setenv("LLM_MODEL", "")
    assert m.model_name() == "openai/gpt-oss-120b"


def test_gemini_request_shape_and_key_only_in_header(monkeypatch):
    import requests
    from sentinel import explain_llm as m
    seen = {}

    class R:
        status_code = 200
        text = ""
        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "ok "}, {"text": "text"}]}}]}

    monkeypatch.setattr(requests, "post", lambda url, headers=None, json=None, timeout=None:
                        (seen.update(url=url, headers=headers, body=json), R())[1])
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    monkeypatch.setenv("LLM_MODEL", "gemini-test")
    assert m.gemini_llm("SECRETKEY")("hello") == "ok text"
    assert seen["url"].endswith("/models/gemini-test:generateContent")
    assert "SECRETKEY" not in seen["url"] and seen["headers"]["x-goog-api-key"] == "SECRETKEY"


def test_groq_gpt_oss_gets_reasoning_effort_and_empty_content_falls_back(monkeypatch):
    import requests
    from sentinel import explain_llm as m
    seen = {}

    class R:
        status_code = 200
        text = ""
        def json(self):
            return {"choices": [{"message": {"content": None, "reasoning": "thinking..."}}]}

    monkeypatch.setattr(requests, "post", lambda url, headers=None, json=None, timeout=None:
                        (seen.update(body=json), R())[1])
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    assert m.model_name() == "openai/gpt-oss-120b"
    assert m.groq_llm("k")("p") == ""
    assert seen["body"]["reasoning_effort"] == "low" and seen["body"]["max_completion_tokens"] >= 1024
    assert explain(V, m.groq_llm("k"), template_narrative)["reasons"] == ["empty answer"]
    monkeypatch.setenv("LLM_MODEL", "llama-test")
    m.groq_llm("k")("p")
    assert "reasoning_effort" not in seen["body"]


def test_http_error_becomes_template_fallback(monkeypatch, capsys):
    import requests
    from sentinel import explain_llm as m

    class R:
        status_code = 404
        text = "model not found"

    monkeypatch.setattr(requests, "post", lambda *a, **k: R())
    monkeypatch.setenv("LLM_PROVIDER", "gemini")
    out = m.explain(V, m.gemini_llm("k"), template_narrative)
    assert out["source"] == "template" and out["reasons"] == ["LLM error: RuntimeError"]
    assert "HTTP 404" in capsys.readouterr().err


def test_transient_failures_are_not_cached_so_a_later_click_can_succeed(tmp_path):
    state = {"n": 0}

    def flaky(prompt):
        state["n"] += 1
        if state["n"] == 1:
            raise TimeoutError("slow")
        return GOOD

    client = make_client(tmp_path, llm=flaky)
    key = V["cluster_id"]
    first = client.post(f"/api/clusters/{key}/explain").json()
    second = client.post(f"/api/clusters/{key}/explain").json()
    third = client.post(f"/api/clusters/{key}/explain").json()
    assert first["source"] == "template" and first["reasons"] == ["LLM error: TimeoutError"]
    assert second["source"] == "llm" and third == second and state["n"] == 2


def test_score_note_does_not_claim_calibration():
    from sentinel.evidence import score_breakdown
    note = score_breakdown({"size": 3, "density": 1.0, "avg_shared_types": 2.0, "risk_score": 63.1})["note"]
    assert "not been shown" in note


def test_reasoning_blocks_are_stripped_before_validation():
    from sentinel.explain_llm import clean_answer
    leaked = "<think>S1: F1 (6), F9 (75.1). facts accurately represented?</think>" + GOOD
    assert clean_answer(leaked) == GOOD
    assert explain(V, lambda p: leaked, template_narrative)["source"] == "llm"


def test_prompt_demands_only_final_sentences():
    assert "Reply with only the final sentences" in build_prompt(fact_list(V))


def test_scratch_work_in_the_answer_is_rejected_and_logged(capsys):
    scratch = "Let me draft. S1: F1 (6), F9 (75.1), F11 (60). S2: F4 (6), F5 ($140.00)."
    out = explain(V, lambda p: scratch, template_narrative)
    assert out["source"] == "template" and any("without a citation" in r for r in out["reasons"])
    assert "LLM answer rejected" in capsys.readouterr().err


def test_groq_gpt_oss_hides_reasoning(monkeypatch):
    import requests
    from sentinel import explain_llm as m
    seen = {}

    class R:
        status_code = 200
        text = ""
        def json(self):
            return {"choices": [{"message": {"content": "x"}}]}

    monkeypatch.setattr(requests, "post", lambda url, headers=None, json=None, timeout=None:
                        (seen.update(body=json), R())[1])
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("LLM_MODEL", raising=False)
    m.groq_llm("k")("p")
    assert seen["body"]["include_reasoning"] is False and "reasoning_format" not in seen["body"]


def test_cut_off_answer_is_rescued_when_the_finished_sentences_validate():
    from sentinel.explain_llm import trim_incomplete
    cut = ("6 accounts [F1] are linked through 1 shared device [F6]. "
           "They made 6 payments [F4] totalling $140.00 [F5]. In total, 6 payments [F")
    assert trim_incomplete(cut).endswith("[F5].")
    out = explain(V, lambda p: cut, template_narrative)
    assert out["source"] == "llm" and "[F]" not in out["text"] and out["text"].endswith("[F5].")
    assert trim_incomplete("Complete sentence [F1].") == "Complete sentence [F1]."


def test_token_budget_defaults_and_override(monkeypatch):
    import requests
    from sentinel import explain_llm as m
    seen = {}

    class R:
        status_code = 200
        text = ""
        def json(self):
            return {"choices": [{"message": {"content": "x"}, "finish_reason": "length"}]}

    monkeypatch.setattr(requests, "post", lambda url, headers=None, json=None, timeout=None:
                        (seen.update(body=json), R())[1])
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.delenv("LLM_MAX_TOKENS", raising=False)
    m.groq_llm("k")("p")
    assert seen["body"]["max_completion_tokens"] == 4096
    monkeypatch.setenv("LLM_MAX_TOKENS", "6000")
    m.groq_llm("k")("p")
    assert seen["body"]["max_completion_tokens"] == 6000


def test_template_fallbacks_are_not_cached_so_the_next_open_can_get_an_ai_answer(tmp_path):
    answers = iter(["There were 9 payments.", GOOD])      # first answer is rejected by the validator
    client = make_client(tmp_path, llm=lambda prompt: next(answers))
    key = V["cluster_id"]
    first = client.post(f"/api/clusters/{key}/explain").json()
    second = client.post(f"/api/clusters/{key}/explain").json()
    assert first["source"] == "template" and second["source"] == "llm"
