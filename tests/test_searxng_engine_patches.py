from __future__ import annotations

from scripts.patch_searxng_engines import (
    patch_baidu_source,
    patch_searxng_engines,
    patch_sogou_source,
)


SOGOU_SOURCE = '''from searx.exceptions import SearxEngineCaptchaException

def response(resp):
    if (
        resp.status_code == 302
        and resp.next_request is not None
        and str(resp.next_request.url).startswith("http://www.sogou.com/antispider")
    ):
        raise SearxEngineCaptchaException()
    dom = resp.html()
    return []
'''

BAIDU_SOURCE = '''def response(resp):
    text = resp.text
    data = json.loads(text, strict=False)
    if data.get("antiFlag") == 1:
        raise SearxEngineAccessDeniedException()
    return []
'''


def test_sogou_patch_uses_location_header_instead_of_httpx_response_attribute():
    patched, changed = patch_sogou_source(SOGOU_SOURCE)
    assert changed is True
    assert "resp.next_request" not in patched
    assert 'resp.headers.get("Location", "")' in patched
    assert '"/antispider" in' in patched
    assert "SearxEngineAccessDeniedException" in patched
    assert "if not resp.text or not resp.text.strip():" in patched
    assert "suspended_time=180" in patched


def test_sogou_patch_handles_empty_response_and_is_idempotent():
    first, changed = patch_sogou_source(SOGOU_SOURCE)
    second, changed_again = patch_sogou_source(first)
    assert changed is True
    assert changed_again is False
    assert second == first


def test_baidu_non_json_response_is_classified_as_captcha():
    patched, changed = patch_baidu_source(BAIDU_SOURCE)
    assert changed is True
    assert "except json.JSONDecodeError as exc:" in patched
    assert "raise SearxEngineCaptchaException() from exc" in patched


def test_baidu_patch_is_idempotent():
    first, changed = patch_baidu_source(BAIDU_SOURCE)
    second, changed_again = patch_baidu_source(first)
    assert changed is True
    assert changed_again is False
    assert second == first



def test_image_patcher_removes_stale_engine_bytecode_caches(tmp_path):
    engine_dir = tmp_path / "searx" / "engines"
    cache_dir = engine_dir / "__pycache__"
    cache_dir.mkdir(parents=True)
    (engine_dir / "sogou.py").write_text(SOGOU_SOURCE, encoding="utf-8")
    (engine_dir / "baidu.py").write_text(BAIDU_SOURCE, encoding="utf-8")
    stale = [
        cache_dir / "sogou.cpython-314.pyc",
        cache_dir / "sogou.cpython-314.opt-1.pyc",
        cache_dir / "baidu.cpython-314.pyc",
        cache_dir / "baidu.cpython-314.opt-1.pyc",
    ]
    for path in stale:
        path.write_bytes(b"stale bytecode")
    unrelated = cache_dir / "bing.cpython-314.pyc"
    unrelated.write_bytes(b"unrelated bytecode")

    changed = patch_searxng_engines(tmp_path)

    assert set(changed) == {"sogou.py", "baidu.py"}
    assert all(not path.exists() for path in stale)
    assert unrelated.exists()
    assert "resp.next_request" not in (engine_dir / "sogou.py").read_text(encoding="utf-8")
    assert "except json.JSONDecodeError as exc:" in (
        engine_dir / "baidu.py"
    ).read_text(encoding="utf-8")


def test_image_patcher_clears_bytecode_even_when_sources_are_already_patched(tmp_path):
    engine_dir = tmp_path / "searx" / "engines"
    cache_dir = engine_dir / "__pycache__"
    cache_dir.mkdir(parents=True)
    sogou, _ = patch_sogou_source(SOGOU_SOURCE)
    baidu, _ = patch_baidu_source(BAIDU_SOURCE)
    (engine_dir / "sogou.py").write_text(sogou, encoding="utf-8")
    (engine_dir / "baidu.py").write_text(baidu, encoding="utf-8")
    stale = cache_dir / "sogou.cpython-314.pyc"
    stale.write_bytes(b"stale")

    changed = patch_searxng_engines(tmp_path)

    assert changed == ()
    assert not stale.exists()
