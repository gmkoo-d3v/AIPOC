"""Reproduce rewriting failures without external models."""
import json
from unittest.mock import Mock

import pytest

from documind.actor_critic import orchestrator as loop
from documind.target_optimizer import optimizer
from documind.target_optimizer.guardrail import TargetGuardrail
from documind.target_optimizer.optimizer import TargetOptimizer


def run_loop(monkeypatch, scores, **options):
    outputs = []
    for i, score in enumerate(scores):
        outputs.extend([f"draft {i}", json.dumps({"score": score, "feedback": "simplify"})])
    actor = Mock(side_effect=outputs)
    monkeypatch.setattr(loop, "call_llm", actor)
    return loop.generate_with_critic_loop("fake", "Guide: {text}", "source", **options), actor


def finish(generator, decision=None):
    with pytest.raises(StopIteration) as stop:
        generator.send(decision)
    return stop.value.value


def test_no_extra_retries_and_refinement_uses_the_actual_draft(monkeypatch):
    gen, actor = run_loop(monkeypatch, [60, 50], max_retries=2, extra_retries=0)
    next(gen)
    next(gen)
    assert finish(gen).current_text == "draft 0"
    prompt = actor.call_args_list[2].args[1]
    assert all(part in prompt for part in ("draft 0", "Guide: source", "simplify"))


@pytest.mark.parametrize("choice", ["retry", "auto_run"])
def test_exhaustion_does_not_approve_a_lower_score(monkeypatch, choice):
    gen, _ = run_loop(monkeypatch, [89, 85], max_retries=2)
    assert next(gen).decision_required
    gen.send(choice)
    state = finish(gen, choice if choice == "retry" else None)
    assert state.current_score == 89
    assert not state.decision_required and state.status == "FAIL"


def test_explicit_accept_still_passes(monkeypatch):
    gen, _ = run_loop(monkeypatch, [86], max_retries=1)
    assert next(gen).decision_required
    assert finish(gen, "accept").message == "ACCEPTED"


@pytest.mark.parametrize("score", [True, None, 125, -5, "not a score"])
def test_malformed_scores_are_not_approval(monkeypatch, score):
    gen, _ = run_loop(monkeypatch, [score], max_retries=1, extra_retries=0)
    state = next(gen)
    assert 0 <= state.current_score < 85 and state.status == "FAIL"


def test_numeric_string_score(monkeypatch):
    gen, _ = run_loop(monkeypatch, ["86"])
    assert next(gen).current_score == 86


def test_rollback_and_second_generation_must_both_be_grounded(monkeypatch):
    gen, _ = run_loop(monkeypatch, [96, 90], max_retries=1)
    next(gen)
    state = finish(gen)
    assert state.current_score == 96 and state.message.startswith("ROLLBACK")
    engine = TargetOptimizer("fake")
    source = "재고는 7개입니다."
    monkeypatch.setattr(optimizer, "call_llm", lambda *_: "재고가 99개입니다.")
    result = engine.finalize_interactive(
        {"guardrail": TargetGuardrail(), "original_text": source}, state
    )
    assert result["rewritten_text"] == source
    assert result["analysis"]["status"] == "FAIL"
    assert result["analysis"]["score"] == 0


@pytest.mark.parametrize("reply", ["", "  ", "Error: unavailable", "API Exception: timeout",
                                  "Exception calling LLM: timeout", "OpenAI API Error 503: down", "총 999원"])
def test_provider_failure_never_becomes_a_document(monkeypatch, reply):
    engine = TargetOptimizer("fake")
    monkeypatch.setattr(optimizer, "call_llm", lambda *_: reply)
    source = "총 100원"
    assert engine._fallback_routine(source, [])["rewritten_text"] == source


def test_invalid_chunk_size_is_rejected_without_looping():
    with pytest.raises(ValueError):
        TargetOptimizer("fake")._split_text("", 0)


def test_korean_date_components_cannot_be_swapped():
    source = "시작은 2025년 3월 1일, 종료는 2025년 4월 2일입니다."
    assert not TargetGuardrail().verify_all(source, "시작은 2025년 4월 1일입니다.")


def test_codex_parallel_jobs_use_independent_output_files(monkeypatch, tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from threading import Barrier
    from documind.llm import providers

    # The adapter must not overwrite an unrelated local file.
    monkeypatch.chdir(tmp_path)
    previous = tmp_path / "codex_out.txt"
    previous.write_text("unsaved work")
    barrier = Barrier(2, timeout=5)
    outputs = []

    def generate(command, **kwargs):
        output = Path(command[command.index("--output-last-message") + 1])
        output.write_text(kwargs["input"])
        outputs.append(output)
        barrier.wait()
        return Mock(returncode=0)

    monkeypatch.setattr(providers.subprocess, "run", generate)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda value: providers.call_llm("Codex", value), ["one", "two"]))
    assert results == ["one", "two"]
    assert previous.read_text() == "unsaved work"
    assert len(set(outputs)) == 2 and not any(p.exists() for p in outputs)


@pytest.mark.parametrize("first", [True, False])
def test_provider_failure_is_not_graded(monkeypatch, first):
    unavailable = "API Exception: timeout"
    responses = [unavailable] if first else ["valid", '{"score":91}', unavailable]
    call = Mock(side_effect=responses)
    monkeypatch.setattr(loop, "call_llm", call)
    gen = loop.generate_with_critic_loop("fake", "{text}", "source")
    if not first:
        next(gen)
    state = finish(gen)
    assert state.current_text == ("" if first else "valid")
    assert state.status == ("FAIL" if first else "PASS")
    assert call.call_count == len(responses)


@pytest.mark.parametrize("name", ["OpenAI API", "Claude API", "Gemini API"])
def test_api_wait_is_bounded(monkeypatch, name):
    from documind.llm import providers

    post = Mock(side_effect=TimeoutError("no response"))
    monkeypatch.setattr(providers, "get_api_key", lambda *_: "test")
    monkeypatch.setattr(providers.requests, "post", post)
    reply = providers.call_llm(name, "draft")
    assert providers.generation_failed(reply)
    assert post.call_args.kwargs["timeout"] > 0
