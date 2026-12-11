"""Tests for followup/render.py: the kit design, the layout checks and the email files.

Rules proved (CLAUDE.md "Rendering", change 4; followup_brief.md "max. one page"):
- the kit's own example_kleefeld_data.json renders to exactly 1 page with no overflow
  (so the checks agree with the kit's design)
- too much text fails both checks, and the layout message names the sections that are cut off
- our Kleefeld draft goes through the unchanged kit render.py → 1 page, all files written
- email.txt = the kit text; email.eml has To/Subject, a plain part, an HTML part with real
  bold, and the PDF attached; next_step.ics holds the verified date and time
These tests start a headless browser (Playwright), so they take a few seconds.
"""
import datetime as dt
import email
import json
from email import policy

import pytest

from followup import render
from tests.test_followup_write import kit_case, mocked_draft, write_with

KLEEFELD = json.loads((render.KIT / "example_kleefeld_data.json").read_text())


def kleefeld_written() -> tuple[dict, dict]:
    case = kit_case("kleefeld", dt.date(2026, 3, 11))
    written, _ = write_with(mocked_draft("kleefeld"), case)
    return written, case[2]                                       # (written, dated)


# --- Layout checks ------------------------------------------------------------------------

def test_kit_example_fits_one_page(tmp_path) -> None:
    """The kit's own JSON: fits above the footer, and the kit's render.py makes 1 page."""
    data = KLEEFELD | {"company_logo": render.data_url(render.KIT / KLEEFELD["company_logo"])}
    assert render.check_layout(render.template_html(data))["ok"]
    (tmp_path / "k.json").write_text(json.dumps(data))
    assert render.render_pdf(tmp_path / "k.json", tmp_path / "k.pdf") is None
    assert render.check_one_page(tmp_path / "k.pdf")["detail"] == "1 page"


def test_too_much_text_fails_and_names_the_sections(tmp_path) -> None:
    """6× the situation text: taller than A4, the later sections are named, and the PDF has 2 pages."""
    data = KLEEFELD | {"company_logo": None, "situation": KLEEFELD["situation"] * 6}
    found = render.check_layout(render.template_html(data))
    assert not found["ok"]
    assert found["level"] == "error" and "taller than the A4 page" in found["detail"]
    assert "'Open questions' end below the footer line" in found["detail"]
    (tmp_path / "long.json").write_text(json.dumps(data))
    render.render_pdf(tmp_path / "long.json", tmp_path / "long.pdf")
    assert render.check_one_page(tmp_path / "long.pdf") == {
        "name": "onepager_is_one_page", "ok": False, "level": "error", "detail": "2 pages: shorten the text"}


def test_full_page_is_only_a_warning() -> None:
    """4 → 7 open questions: fits, then a full page (warning, footer in the margin), then cut off (error).
    The counts were measured on the kit page: it has ~34 px free, the bottom margin is ~42 px."""
    level = lambda n: render.check_layout(render.template_html(
        KLEEFELD | {"company_logo": None, "open_questions": [f"Question {i}" for i in range(n)]}))
    assert level(4)["ok"]
    assert (level(5)["ok"], level(5)["level"]) == (False, "warning") and "into the bottom margin" in level(5)["detail"]
    assert level(7)["level"] == "error"


def test_no_logo_shows_the_company_name() -> None:
    """A null logo (vendor has none, or a dead link) → the name chip, never a broken image."""
    html = render.template_html(KLEEFELD | {"company_logo": None})
    assert '<span class="chip">Kleefeld Data GmbH</span>' in html


# --- The full run ------------------------------------------------------------------------------

@pytest.fixture(scope="module")
def rendered(tmp_path_factory) -> dict:
    """One full render of our Kleefeld draft (the browser is slow, so the tests share it)."""
    written, dated = kleefeld_written()
    folder = tmp_path_factory.mktemp("kleefeld")
    return render.run(written, dated, folder) | {"written": written}


def test_run_writes_every_file_and_passes(rendered: dict) -> None:
    assert rendered["problem"] is None
    assert [c["ok"] for c in rendered["checks"]] == [True, True]
    assert {name for name, path in rendered["files"].items() if path and path.exists()} == {"json", "pdf", "png", "txt", "eml", "ics"}
    saved = json.loads(rendered["files"]["json"].read_text())
    assert saved["company"] == "Kleefeld Data GmbH" and saved["labels"]["how"] == "How we get you there"


def test_email_txt_is_the_kit_text(rendered: dict) -> None:
    text = rendered["files"]["txt"].read_text()
    assert text.startswith("To: Lea Kleefeld <lea@kleefeld.example>, Felix Rauch <felix@kleefeld.example>\n"
                           "Subject: Kleefeld Data × Secfix: summary and next steps\n\nHi Lea, hi Felix,")
    assert "**Next step:** platform demo with your CEO Martin on Wednesday, 18 March, 15:00." in text


def test_eml_is_a_real_email_with_the_pdf(rendered: dict) -> None:
    message = email.message_from_bytes(rendered["files"]["eml"].read_bytes(), policy=policy.default)
    assert message["From"] == "Lena Vogt <lena@secfix.example>"
    assert message["Subject"] == "Kleefeld Data × Secfix: summary and next steps"
    plain = message.get_body(("plain",)).get_content()
    html = message.get_body(("html",)).get_content()
    assert "Next step: platform demo" in plain and "**" not in plain        # no markdown stars
    assert "<b>Next step:</b> platform demo" in html and "<li>" in html     # real bold and bullets
    attachment = next(message.iter_attachments())
    assert attachment.get_filename() == "onepager.pdf" and attachment.get_content()[:4] == b"%PDF"


def test_ics_has_the_verified_meeting(rendered: dict) -> None:
    ics = rendered["files"]["ics"].read_text()
    assert "DTSTART:20260318T150000\n" in ics.replace("\r\n", "\n")
    assert "DTEND:20260318T160000" in ics
    assert "SUMMARY:Demo with your CEO Martin (Lena sends the invite)" in ics
    assert "ATTENDEE;CN=Lea Kleefeld:mailto:lea@kleefeld.example" in ics


def test_no_ics_without_a_verified_date(tmp_path) -> None:
    step = {"status": "marker", "date": None, "time": None}
    assert render.write_ics(step, "x", {"to": []}, {"name": "A", "email": "a@x"}, tmp_path) is None


# --- Small helpers --------------------------------------------------------------------------

def test_folder_name() -> None:
    assert render.folder_name("Brandtwerk Software") == "brandtwerk-software"
    assert render.folder_name("Südflow & Co") == "suedflow-co"


def test_email_html_escapes_and_bolds() -> None:
    assert render.email_html("**Next step:** <demo> & more") == "<p><b>Next step:</b> &lt;demo&gt; &amp; more</p>"
    assert render.email_html("What we heard:\n- a\n- b") == "What we heard:<ul><li>a</li><li>b</li></ul>"
