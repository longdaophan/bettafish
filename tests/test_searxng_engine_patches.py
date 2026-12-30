from __future__ import annotations

from scripts.patch_searxng_engines import (
    patch_baidu_source,
    patch_sogou_source,
)


SOGOU_SOURCE = '''def response(resp):
    if (
        resp.status_code == 302
        and resp.next_request is not None
        and str(resp.next_request.url).startswith("http://www.sogou.com/antispider")
    ):
        raise SearxEngineCaptchaException()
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


def test_sogou_patch_is_idempotent():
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
