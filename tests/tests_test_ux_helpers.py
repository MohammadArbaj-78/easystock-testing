from core import ux_helpers


def test_helper_is_installed_once_and_stays_invisible(monkeypatch):
    calls = []
    monkeypatch.setattr(ux_helpers.components, "html", lambda html, **kw: calls.append((html, kw)), raising=False)
    ux_helpers.render_mobile_ux()
    html, kw = calls[0]
    assert kw.get("height") == 0
    assert "__easystockUxV1" in html                      # installs only once per browser page
    assert "es-kb" in html and "es-nav" in html
    assert 'data-testid="stMain"' in html                 # the sidebar's own faded items are never hidden
    assert "catch (e)" in html                            # best effort: never an error on the page
