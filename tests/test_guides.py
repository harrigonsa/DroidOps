"""Guías de conexión por marca: completas, bien formadas y con las capturas de texto alineadas."""

from droidops.core.guides import guide_html, guide_text, load_guides, parse_guides

BRANDS = ["samsung", "xiaomi", "motorola", "oppo", "huawei", "other"]


def test_every_brand_has_a_guide():
    guides = load_guides()
    assert [g.brand for g in guides.guides] == BRANDS
    for g in guides.guides:
        assert len(g.steps) >= 3, g.brand
        assert any("Depuración" in s.text for s in g.steps), g.brand
    assert guides.common_problems and guides.when_done


def test_text_screens_are_rectangular_boxes():
    for g in load_guides().guides:
        for step in g.steps:
            if not step.screen:
                continue
            widths = {len(line) for line in step.screen}
            assert len(widths) == 1, (g.brand, step.screen)
            assert step.screen[0].startswith("┌") and step.screen[-1].startswith("└"), g.brand


def test_unknown_brand_falls_back_to_generic_guide():
    guides = load_guides()
    assert guides.for_brand("nokia").brand == "other"
    assert guides.for_brand(None).brand == "other"


def test_html_escapes_and_includes_problems():
    guides = parse_guides({
        "comunes": {"problemas": [{"sintoma": "<b>x</b>", "solucion": "y"}], "al_terminar": ["apagar"]},
        "guias": [{"marca": "other", "titulo": "T", "pasos": ["paso <1>", {"texto": "dos", "pantalla": ["┌┐", "└┘"]}]}],
    })
    html = guide_html(guides.guides[0], guides)
    assert "&lt;b&gt;x&lt;/b&gt;" in html and "paso &lt;1&gt;" in html and "<pre" in html
    text = guide_text(guides.guides[0], guides)
    assert "1. paso <1>" in text and "Al terminar:" in text


def test_samsung_guide_links_driver():
    samsung = load_guides().for_brand("samsung")
    assert samsung.link and "samsung.com" in samsung.link[1]
