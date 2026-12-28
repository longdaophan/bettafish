"""Probe configured SearXNG engines individually through their !bang shortcuts.

This is an operator-run smoke test, not a CAPTCHA bypass or load test. Each
probe sends one JSON request to exactly one selected SearXNG engine.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from OpportunityEngine.engine_config import load_enabled_engines


@dataclass(frozen=True)
class EngineTarget:
    name: str
    shortcut: str


def load_configured_targets(path: str | Path | None = None) -> tuple[EngineTarget, ...]:
    """Load the provider names and shortcuts written by the Windows launcher."""
    return tuple(
        EngineTarget(name, shortcut)
        for name, shortcut in load_enabled_engines(path)
    )


@dataclass
class ProbeResult:
    engine: str
    shortcut: str
    status: str
    result_count: int = 0
    error: str | None = None
    upstream_errors: list[str] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _format_upstream_failures(value: Any) -> list[str]:
    """Normalize SearXNG JSON error tuples/dicts for readable output."""
    if not isinstance(value, list):
        return []
    failures: list[str] = []
    for item in value:
        if isinstance(item, dict):
            engine = item.get("engine") or item.get("name") or "unknown"
            error = item.get("error") or item.get("message") or "unspecified error"
        elif isinstance(item, (tuple, list)):
            engine = item[0] if item else "unknown"
            error = item[1] if len(item) > 1 else "unspecified engine error"
        else:
            engine, error = "unknown", item
        failures.append(
            f"{' '.join(str(engine).split())}: "
            f"{' '.join(str(error).split())}"[:240]
        )
    return failures[:10]


def probe_engine(
    base_url: str,
    target: EngineTarget,
    timeout: float = 12.0,
    session: requests.Session | None = None,
) -> ProbeResult:
    """Run one low-volume, engine-targeted JSON request."""
    client = session or requests.Session()
    should_close = session is None
    try:
        try:
            response = client.get(
                f"{base_url.rstrip('/')}/search",
                params={
                    "q": f"!{target.shortcut} SearXNG search engine",
                    "format": "json",
                    "language": "all",
                    "safesearch": 0,
                },
                timeout=max(1.0, float(timeout)),
            )
            response.raise_for_status()
        except requests.Timeout:
            return ProbeResult(
                target.name,
                target.shortcut,
                "timeout",
                error="Timed out while querying the selected SearXNG engine.",
            )
        except requests.HTTPError as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code is None:
                status_code = getattr(response, "status_code", "unknown")
            return ProbeResult(
                target.name,
                target.shortcut,
                "http_error",
                error=f"SearXNG returned HTTP {status_code}.",
            )
        except requests.RequestException as exc:
            return ProbeResult(
                target.name,
                target.shortcut,
                "connection_error",
                error=f"Could not reach the configured SearXNG endpoint ({type(exc).__name__}).",
            )

        try:
            payload = response.json()
        except ValueError:
            return ProbeResult(
                target.name,
                target.shortcut,
                "invalid_response",
                error="SearXNG did not return valid JSON; confirm JSON output is enabled.",
            )

        if not isinstance(payload, dict) or not isinstance(payload.get("results", []), list):
            return ProbeResult(
                target.name,
                target.shortcut,
                "invalid_response",
                error="SearXNG returned an unexpected JSON structure.",
            )

        failures = _format_upstream_failures(payload.get("unresponsive_engines", []))
        results = payload.get("results", [])
        result_count = len(results)
        if failures:
            status = "upstream_error"
            error = "; ".join(failures[:3])[:500]
        elif result_count:
            status, error = "passed", None
        else:
            status = "no_results"
            error = (
                "The selected engine responded but returned no results "
                "for the probe query."
            )

        return ProbeResult(
            target.name,
            target.shortcut,
            status,
            result_count=result_count,
            error=error,
            upstream_errors=failures,
        )
    finally:
        if should_close:
            client.close()


def run_smoke_test(
    base_url: str = "http://127.0.0.1:8888",
    timeout: float = 12.0,
    session: requests.Session | None = None,
    engines: tuple[EngineTarget, ...] | None = None,
) -> list[ProbeResult]:
    """Probe the launcher's configured engines once, sequentially."""
    targets = tuple(engines) if engines is not None else load_configured_targets()
    if not targets:
        raise ValueError(
            "No SearXNG engines are configured. Run the Local Prospect Radar .bat first."
        )
    client = session or requests.Session()
    should_close = session is None
    try:
        return [
            probe_engine(base_url, target, timeout=timeout, session=client)
            for target in targets
        ]
    finally:
        if should_close:
            client.close()


def main(argv: list[str] | None = None, session: requests.Session | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8888")
    parser.add_argument("--timeout", type=float, default=12.0)
    args = parser.parse_args(argv)

    try:
        results = run_smoke_test(args.base_url, args.timeout, session=session)
    except ValueError as exc:
        print(json.dumps([ProbeResult(
            "configuration", "", "configuration_error", error=str(exc)
        ).to_dict()], indent=2))
        return 1
    print(json.dumps([result.to_dict() for result in results], indent=2))
    return 0 if results and all(result.status == "passed" for result in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
