#!/usr/bin/env python3
"""Apply narrow compatibility fixes to the official SearXNG engine modules.

The upstream Sogou engine still references httpx-only ``resp.next_request``
after the transport migrated to curl_cffi, and it assumes its response body is
non-empty HTML. Baidu can return a non-JSON anti-bot interstitial while its
engine assumes every response is JSON.
This patch keeps the upstream engines otherwise unchanged and fails closed if
their source changes in an unexpected way.
"""

from __future__ import annotations

import argparse
from pathlib import Path


SOGOU_OLD = """    if (
        resp.status_code == 302
        and resp.next_request is not None
        and str(resp.next_request.url).startswith("http://www.sogou.com/antispider")
    ):
"""
SOGOU_NEW = """    if (
        resp.status_code == 302
        and "/antispider" in str(resp.headers.get("Location", ""))
    ):
"""

SOGOU_IMPORT_OLD = "from searx.exceptions import SearxEngineCaptchaException"
SOGOU_IMPORT_NEW = (
    "from searx.exceptions import "
    "SearxEngineAccessDeniedException, SearxEngineCaptchaException"
)
SOGOU_EMPTY_OLD = "    dom = resp.html()\\n"
SOGOU_EMPTY_NEW = """    if not resp.text or not resp.text.strip():
        raise SearxEngineAccessDeniedException(
            suspended_time=180,
            message="Empty response",
        )

    dom = resp.html()
"""

BAIDU_OLD = "    data = json.loads(text, strict=False)\n"
BAIDU_NEW = """    try:
        data = json.loads(text, strict=False)
    except json.JSONDecodeError as exc:
        # Baidu may return a CAPTCHA/interstitial page instead of JSON.
        raise SearxEngineCaptchaException() from exc
"""


def patch_sogou_source(source: str) -> tuple[str, bool]:
    changed = False
    count = source.count(SOGOU_OLD)
    if count == 1:
        source = source.replace(SOGOU_OLD, SOGOU_NEW, 1)
        changed = True
    elif count > 1:
        raise RuntimeError("Sogou source contains multiple legacy redirect checks.")
    elif (
        "resp.next_request" in source
        or '"/antispider" in str(resp.headers.get("Location", ""))' not in source
    ):
        raise RuntimeError(
            "Unrecognized Sogou engine source: expected the known next_request "
            "check or an equivalent Location-header fix."
        )

    if SOGOU_IMPORT_OLD in source:
        source = source.replace(SOGOU_IMPORT_OLD, SOGOU_IMPORT_NEW, 1)
        changed = True
    elif "SearxEngineAccessDeniedException" not in source:
        raise RuntimeError(
            "Unrecognized Sogou imports: expected SearxEngineCaptchaException "
            "or the patched access-denied exception."
        )

    if "if not resp.text or not resp.text.strip():" not in source:
        count = source.count(SOGOU_EMPTY_OLD)
        if count != 1:
            raise RuntimeError(
                "Unrecognized Sogou response parser: expected one resp.html() call."
            )
        source = source.replace(SOGOU_EMPTY_OLD, SOGOU_EMPTY_NEW, 1)
        changed = True

    return source, changed


def patch_baidu_source(source: str) -> tuple[str, bool]:
    already_fixed = (
        "except json.JSONDecodeError as exc:" in source
        and "raise SearxEngineCaptchaException() from exc" in source
    )
    if already_fixed:
        return source, False

    count = source.count(BAIDU_OLD)
    if count == 1:
        return source.replace(BAIDU_OLD, BAIDU_NEW, 1), True
    if count > 1:
        raise RuntimeError("Baidu source contains multiple JSON parsing statements.")
    raise RuntimeError(
        "Unrecognized Baidu engine source: expected the known JSON parser "
        "or an equivalent CAPTCHA guard."
    )


def invalidate_engine_bytecode(engine_dir: Path) -> tuple[str, ...]:
    """Remove cached bytecode for patched modules, including optimized variants."""
    removed: list[str] = []
    cache_dir = engine_dir / "__pycache__"
    for module_name in ("sogou", "baidu"):
        candidates = list(cache_dir.glob(f"{module_name}.*.pyc"))
        candidates.extend(engine_dir.glob(f"{module_name}.pyc"))
        for candidate in candidates:
            if candidate.is_file():
                candidate.unlink()
                removed.append(candidate.name)
    return tuple(removed)


def patch_searxng_engines(searxng_root: str | Path) -> tuple[str, ...]:
    root = Path(searxng_root)
    engine_dir = root / "searx" / "engines"
    sogou_path = engine_dir / "sogou.py"
    baidu_path = engine_dir / "baidu.py"
    if not sogou_path.is_file() or not baidu_path.is_file():
        raise FileNotFoundError(f"Could not find SearXNG engine sources under {engine_dir}")

    changed: list[str] = []
    for path, patcher in (
        (sogou_path, patch_sogou_source),
        (baidu_path, patch_baidu_source),
    ):
        original = path.read_text(encoding="utf-8")
        patched, did_change = patcher(original)
        if did_change:
            path.write_text(patched, encoding="utf-8")
            changed.append(path.name)

    # Also clear caches if source already looked patched: a stale .pyc from a
    # previous image build must never execute the pre-patch SearXNG code.
    invalidate_engine_bytecode(engine_dir)
    return tuple(changed)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default="/usr/local/searxng")
    args = parser.parse_args(argv)
    try:
        changed = patch_searxng_engines(args.root)
    except (OSError, RuntimeError) as exc:
        print(f"SearXNG engine compatibility patch failed: {exc}", flush=True)
        return 1
    print(
        "SearXNG engine compatibility patches applied: "
        + (", ".join(changed) if changed else "upstream already contains both fixes")
        + "; stale Sogou/Baidu bytecode caches cleared",
        flush=True,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
