from __future__ import annotations

import json

import pytest
import requests

from scripts.searxng_engine_smoke_test import (
    EngineTarget,
    load_configured_targets,
    main,
    probe_engine,
    run_smoke_test,
)


TEST_ENGINES = (
    EngineTarget("Bing", "bi"),
    EngineTarget("Brave", "br"),
    EngineTarget("Qwant", "qw"),
    EngineTarget("Yahoo", "yh"),
)


_DEFAULT_PAYLOAD = object()


class FakeResponse:
    def __init__(self, payload=_DEFAULT_PAYLOAD, status_code=200, error=None):
        self.payload = (
            {"results": [{"url": "https://example.com"}]}
            if payload is _DEFAULT_PAYLOAD else payload
        )
        self.status_code = status_code
        self.error = error

    def raise_for_status(self):
        if self.error:
            raise self.error
        if self.status_code >= 400:
            error = requests.HTTPError(f"HTTP {self.status_code}")
            error.response = self
            raise error

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.closed = False

    def get(self, url, params, timeout):
        self.calls.append((url, params, timeout))
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response

    def close(self):
        self.closed = True


def test_probe_targets_are_loaded_from_launcher_file(tmp_path):
    config = tmp_path / "searxng-engine-config.json"
    config.write_text(json.dumps({
        "schema_version": 1,
        "enabled_engines": [
            {"name": "Custom Engine A", "shortcut": "a1"},
            {"name": "Custom Engine B", "shortcut": "b2"},
        ],
    }), encoding="utf-8")
    assert load_configured_targets(config) == (
        EngineTarget("Custom Engine A", "a1"),
        EngineTarget("Custom Engine B", "b2"),
    )


def test_probe_targets_one_engine_with_json_and_preserves_injected_session():
    session = FakeSession([FakeResponse()])
    result = probe_engine(
        "http://localhost:8888/",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "passed"
    assert result.result_count == 1
    url, params, timeout = session.calls[0]
    assert url == "http://localhost:8888/search"
    assert params["q"].startswith("!bi ")
    assert params["format"] == "json"
    assert params["language"] == "all"
    assert params["safesearch"] == 0
    assert timeout >= 1.0
    assert not session.closed


def test_probe_closes_a_session_it_creates(monkeypatch):
    session = FakeSession([FakeResponse()])
    monkeypatch.setattr(
        "scripts.searxng_engine_smoke_test.requests.Session",
        lambda: session,
    )
    result = probe_engine("http://localhost:8888", EngineTarget("Bing", "bi"))
    assert result.status == "passed"
    assert session.closed


def test_timeout_argument_is_clamped_to_a_positive_value():
    session = FakeSession([FakeResponse()])
    probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        timeout=0,
        session=session,
    )
    assert session.calls[0][2] == 1.0


def test_probe_reports_zero_results_separately_from_transport_failure():
    session = FakeSession([FakeResponse({"results": []})])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Brave", "br"),
        session=session,
    )
    assert result.status == "no_results"
    assert result.result_count == 0
    assert result.error


def test_probe_surfaces_unresponsive_engine_details():
    session = FakeSession([FakeResponse({
        "results": [],
        "unresponsive_engines": [["qwant", "CAPTCHA or HTTP 429"]],
    })])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Qwant", "qw"),
        session=session,
    )
    assert result.status == "upstream_error"
    assert result.upstream_errors == ["qwant: CAPTCHA or HTTP 429"]
    assert "qwant" in result.error


def test_probe_accepts_dictionary_engine_failure_shape():
    session = FakeSession([FakeResponse({
        "results": [],
        "unresponsive_engines": [{"engine": "yahoo", "error": "timeout"}],
    })])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Yahoo", "yh"),
        session=session,
    )
    assert result.status == "upstream_error"
    assert result.upstream_errors == ["yahoo: timeout"]


def test_probe_reports_timeout_without_retrying():
    session = FakeSession([requests.Timeout("upstream timeout")])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Qwant", "qw"),
        session=session,
    )
    assert result.status == "timeout"
    assert len(session.calls) == 1


def test_probe_reports_http_403_without_attempting_to_bypass_it():
    session = FakeSession([FakeResponse(status_code=403)])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "http_error"
    assert "403" in result.error
    assert len(session.calls) == 1


def test_probe_reports_http_429_without_retrying():
    session = FakeSession([FakeResponse(status_code=429)])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "http_error"
    assert "429" in result.error
    assert len(session.calls) == 1


def test_probe_reports_connection_errors_without_exposing_request_details():
    session = FakeSession([requests.ConnectionError("private connection info")])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "connection_error"
    assert "ConnectionError" in result.error
    assert "private connection info" not in result.error


@pytest.mark.parametrize("payload", [None, [], "not-json"])
def test_probe_rejects_invalid_json_shapes(payload):
    session = FakeSession([FakeResponse(payload)])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "invalid_response"


def test_probe_reports_json_decode_exception():
    session = FakeSession([FakeResponse(ValueError("not valid JSON"))])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "invalid_response"
    assert "valid JSON" in result.error


def test_probe_ignores_malformed_unresponsive_engine_metadata():
    session = FakeSession([FakeResponse({
        "results": [{"url": "https://example.com"}],
        "unresponsive_engines": "unexpected shape",
    })])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "passed"
    assert result.upstream_errors == []


def test_probe_rejects_results_field_with_wrong_type():
    session = FakeSession([FakeResponse({"results": {"not": "a list"}})])
    result = probe_engine(
        "http://localhost:8888",
        EngineTarget("Bing", "bi"),
        session=session,
    )
    assert result.status == "invalid_response"


def test_run_smoke_test_checks_configured_engines_sequentially_and_preserves_session():
    session = FakeSession([FakeResponse() for _ in TEST_ENGINES])
    results = run_smoke_test(
        "http://localhost:8888",
        timeout=8,
        session=session,
        engines=TEST_ENGINES,
    )
    assert len(results) == len(TEST_ENGINES)
    assert all(result.status == "passed" for result in results)
    assert len(session.calls) == len(TEST_ENGINES)
    assert [call[1]["q"].split()[0] for call in session.calls] == [
        f"!{item.shortcut}" for item in TEST_ENGINES
    ]
    assert all(call[2] == 8 for call in session.calls)
    assert not session.closed


def test_run_smoke_test_closes_owned_session_when_probe_raises(monkeypatch):
    session = FakeSession([RuntimeError("simulated unexpected failure")])
    monkeypatch.setattr(
        "scripts.searxng_engine_smoke_test.requests.Session",
        lambda: session,
    )
    with pytest.raises(RuntimeError):
        run_smoke_test(engines=TEST_ENGINES)
    assert session.closed


def test_main_emits_json_and_returns_zero_only_when_all_probes_pass(capsys, monkeypatch):
    monkeypatch.setattr(
        "scripts.searxng_engine_smoke_test.load_configured_targets",
        lambda: TEST_ENGINES,
    )
    session = FakeSession([FakeResponse() for _ in TEST_ENGINES])
    assert main(["--base-url", "http://localhost:8888"], session=session) == 0
    output = json.loads(capsys.readouterr().out)
    assert len(output) == len(TEST_ENGINES)
    assert {item["status"] for item in output} == {"passed"}


def test_main_returns_nonzero_when_any_engine_is_unhealthy(capsys, monkeypatch):
    monkeypatch.setattr(
        "scripts.searxng_engine_smoke_test.load_configured_targets",
        lambda: TEST_ENGINES,
    )
    responses = [FakeResponse() for _ in TEST_ENGINES]
    responses[1] = FakeResponse({
        "results": [],
        "unresponsive_engines": [["brave", "HTTP 429"]],
    })
    session = FakeSession(responses)
    assert main([], session=session) == 1
    output = json.loads(capsys.readouterr().out)
    assert output[1]["status"] == "upstream_error"
