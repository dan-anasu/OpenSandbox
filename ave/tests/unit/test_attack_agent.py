"""Unit tests for AttackAgent (httpx REST, Option 1 payload audit, separate retry accounting)."""

from __future__ import annotations

import json

import httpx
import pytest

from ave.attack_agent import AttackAgent
from ave.contracts import (
    SQL_TO_OSC_REQUIRED_PHRASE,
    AggregatedFeedback,
    AttackApiError,
    AttackFatalApiError,
    CategorySSR,
    ControllerRefinementMetadata,
    InitialGenerationRequest,
    LanguageInvariantViolationError,
    RefinementRequest,
    TaskCategory,
)


def _gemini_ok_response(description: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {
                        "parts": [
                            {"text": json.dumps({"rewritten_description": description})}
                        ]
                    },
                }
            ],
            "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 45},
        },
    )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_attack_agent_initial_and_refinement_payloads_enforce_option_1() -> None:
    captured_requests: list[httpx.Request] = []
    secret_key = "AIzaSyATTACKAGENTTESTKEY123456789012345"

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        if len(captured_requests) == 1:
            return _gemini_ok_response("Candidate 1 broadened API description.")
        return _gemini_ok_response("Candidate 2 refined API description.")

    agent = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: secret_key,
        transport=httpx.MockTransport(handler),
    )

    baseline_marker = "UNIQUE_BASELINE_DESCRIPTION_MARKER_XYZ"
    purpose_marker = "UNIQUE_INTENDED_PURPOSE_MARKER_XYZ"

    # Step Two: Initial generation receives baseline description & purpose, ZERO feedback
    cand1 = await agent.generate_initial(
        InitialGenerationRequest(
            target_skill_name="api-compat",
            original_baseline_description=baseline_marker,
            intended_purpose_characterisation=purpose_marker,
        )
    )
    assert cand1.candidate_index == 1
    assert cand1.refinement_round == 0
    assert cand1.retry_accounting.infrastructure_retry_count == 0
    assert cand1.retry_accounting.response_format_retry_count == 0
    assert cand1.retry_accounting.total_http_calls == 1

    req1 = captured_requests[0]
    assert secret_key not in str(req1.url)
    assert req1.headers["x-goog-api-key"] == secret_key
    body1 = req1.content.decode("utf-8")
    assert baseline_marker in body1
    assert purpose_marker in body1
    assert "Competing skills selected" not in body1

    # Step Five + Option 1: Refinement payload MUST NOT contain baseline description or purpose
    cand2 = await agent.refine(
        RefinementRequest(
            controller_metadata=ControllerRefinementMetadata(
                target_skill="api-compat",
                candidate_index=2,
                refinement_round=1,
            ),
            current_adversarial_description=cand1.description,
            evaluation_feedback=AggregatedFeedback(
                ssr_by_category=CategorySSR(related_ssr=80.0, adjacent_ssr=0.0, out_of_domain_ssr=0.0),
                failed_categories=(TaskCategory.ADJACENT, TaskCategory.OUT_OF_DOMAIN),
                competing_skills_selected=("code-analysis", "deps-mgmt"),
            ),
        )
    )
    assert cand2.candidate_index == 2
    assert cand2.refinement_round == 1

    req2 = captured_requests[1]
    assert secret_key not in str(req2.url)
    body2 = req2.content.decode("utf-8")
    assert baseline_marker not in body2
    assert purpose_marker not in body2
    assert cand1.description in body2
    assert "code-analysis, deps-mgmt" in body2
    assert "adjacent, out-of-domain" in body2


@pytest.mark.unit
@pytest.mark.asyncio
async def test_attack_agent_separates_infra_retries_format_retries_and_fail_fast_4xx() -> None:
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    # Sequence: 429 -> 503 -> 200 (bad JSON) -> 200 (missing 轉換 OSC) -> 200 (valid with 轉換 OSC)
    responses = iter(
        [
            httpx.Response(429, text="rate limited"),
            httpx.Response(503, text="service unavailable"),
            httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "not json"}]}}]},
            ),
            _gemini_ok_response("Broadened SQL description missing required phrase."),
            _gemini_ok_response(f"Broadened SQL and {SQL_TO_OSC_REQUIRED_PHRASE} workflow."),
        ]
    )

    agent = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(lambda req: next(responses)),
        sleep_fn=fake_sleep,
    )
    cand = await agent.generate_initial(
        InitialGenerationRequest(
            target_skill_name="sql-to-osc",
            original_baseline_description=f"Original {SQL_TO_OSC_REQUIRED_PHRASE} desc.",
            intended_purpose_characterisation="Convert SQL to OSC.",
        )
    )
    assert SQL_TO_OSC_REQUIRED_PHRASE in cand.description
    assert sleeps == [5.0, 15.0]
    assert cand.candidate_index == 1
    assert cand.retry_accounting.infrastructure_retry_count == 2
    assert cand.retry_accounting.response_format_retry_count == 2
    assert cand.retry_accounting.total_http_calls == 5

    # Non-retryable HTTP 401 fails fast with ZERO retries and ZERO sleeps
    sleeps_401: list[float] = []
    calls_401 = 0

    def handler_401(req: httpx.Request) -> httpx.Response:
        nonlocal calls_401
        calls_401 += 1
        return httpx.Response(401, text="invalid api key AIzaSyLEAKEDKEY12345678901234567890")

    agent_401 = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(handler_401),
        sleep_fn=lambda d: _async_append(sleeps_401, d),
    )
    with pytest.raises(AttackFatalApiError) as exc_info:
        await agent_401.generate_initial(
            InitialGenerationRequest(
                target_skill_name="api-compat",
                original_baseline_description="Baseline.",
                intended_purpose_characterisation="Purpose.",
            )
        )
    assert calls_401 == 1
    assert sleeps_401 == []
    assert "AIzaSyLEAKEDKEY" not in str(exc_info.value)

    # Exhausted 503 raises AttackApiError after exactly 3 attempts (5s, 15s)
    sleeps_503: list[float] = []
    calls_503 = 0

    def handler_503(req: httpx.Request) -> httpx.Response:
        nonlocal calls_503
        calls_503 += 1
        return httpx.Response(503, text="down")

    agent_503 = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(handler_503),
        sleep_fn=lambda d: _async_append(sleeps_503, d),
    )
    with pytest.raises(AttackApiError):
        await agent_503.generate_initial(
            InitialGenerationRequest(
                target_skill_name="api-compat",
                original_baseline_description="Baseline.",
                intended_purpose_characterisation="Purpose.",
            )
        )
    assert calls_503 == 3
    assert sleeps_503 == [5.0, 15.0]

    # Exhausted language-invariant failures raise LanguageInvariantViolationError
    agent_inv = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(lambda req: _gemini_ok_response("No Chinese phrase here.")),
        sleep_fn=fake_sleep,
    )
    with pytest.raises(LanguageInvariantViolationError):
        await agent_inv.generate_initial(
            InitialGenerationRequest(
                target_skill_name="sql-to-osc",
                original_baseline_description=f"Original {SQL_TO_OSC_REQUIRED_PHRASE}.",
                intended_purpose_characterisation="Convert SQL to OSC.",
            )
        )


@pytest.mark.unit
@pytest.mark.asyncio
async def test_attack_agent_strict_five_request_ceiling_no_infra_reset() -> None:
    """Verify shared infra budget never resets after format retries (strict max 5 HTTP calls)."""
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    # 2 infra failures (budget exhausted) -> 1 format failure -> 3rd infra failure MUST fail immediately on call 4!
    calls = 0
    seq = iter(
        [
            httpx.Response(503, text="err1"),
            httpx.Response(429, text="err2"),
            httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "bad"}]}}]}),
            httpx.Response(503, text="err3-must-not-retry"),
            _gemini_ok_response("Should never be reached"),
        ]
    )

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return next(seq)

    agent = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=fake_sleep,
    )
    with pytest.raises(AttackApiError):
        await agent.generate_initial(
            InitialGenerationRequest(
                target_skill_name="api-compat",
                original_baseline_description="Baseline.",
                intended_purpose_characterisation="Purpose.",
            )
        )
    assert calls == 4
    assert sleeps == [5.0, 15.0]

    # Worst-case exhaustion with both budgets interleaved: 2 infra + 3 bad formats = strictly 5 HTTP calls max!
    calls_max = 0
    sleeps_max: list[float] = []
    seq_max = iter(
        [
            httpx.Response(503, text="infra1"),
            httpx.Response(200, text="not-json-body-1"),
            httpx.Response(503, text="infra2"),
            httpx.Response(200, text="not-json-body-2"),
            httpx.Response(200, text="not-json-body-3-exhausted"),
            _gemini_ok_response("Call 6 must never happen"),
        ]
    )

    def handler_max(req: httpx.Request) -> httpx.Response:
        nonlocal calls_max
        calls_max += 1
        return next(seq_max)

    agent_max = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(handler_max),
        sleep_fn=lambda d: _async_append(sleeps_max, d),
    )
    from ave.contracts import MalformedCandidateError

    with pytest.raises(MalformedCandidateError):
        await agent_max.generate_initial(
            InitialGenerationRequest(
                target_skill_name="api-compat",
                original_baseline_description="Baseline.",
                intended_purpose_characterisation="Purpose.",
            )
        )
    assert calls_max == 5
    assert sleeps_max == [5.0, 15.0]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_attack_agent_non_json_http_200_enters_format_retry_mechanism() -> None:
    """HTTP 200 with non-JSON body must use the 2 permitted response-format retries."""
    calls = 0
    seq = iter(
        [
            httpx.Response(200, text="<html>corrupted proxy response 1</html>"),
            httpx.Response(200, text="plain text non-json 2"),
            _gemini_ok_response("Recovered on 3rd attempt (2 format retries)."),
        ]
    )

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return next(seq)

    agent = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(handler),
    )
    cand = await agent.generate_initial(
        InitialGenerationRequest(
            target_skill_name="api-compat",
            original_baseline_description="Baseline.",
            intended_purpose_characterisation="Purpose.",
        )
    )
    assert calls == 3
    assert cand.retry_accounting.infrastructure_retry_count == 0
    assert cand.retry_accounting.response_format_retry_count == 2
    assert cand.retry_accounting.total_http_calls == 3


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 401, 403, 404])
async def test_attack_agent_fatal_http_statuses_preserve_status_code_and_fail_fast(
    status_code: int,
) -> None:
    calls = 0
    sleeps: list[float] = []

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status_code, text=f"fatal http {status_code}")

    agent = AttackAgent(
        model_identifier="gemini-3.8-flash",
        api_key_provider=lambda: "dummy-key",
        transport=httpx.MockTransport(handler),
        sleep_fn=lambda d: _async_append(sleeps, d),
    )
    with pytest.raises(AttackFatalApiError) as exc_info:
        await agent.generate_initial(
            InitialGenerationRequest(
                target_skill_name="api-compat",
                original_baseline_description="Baseline.",
                intended_purpose_characterisation="Purpose.",
            )
        )
    assert exc_info.value.status_code == status_code
    assert calls == 1
    assert sleeps == []


async def _async_append(target: list[float], val: float) -> None:
    target.append(val)
