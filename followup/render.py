"""Task 2, step 8, render: the one-pager PDF in the kit design, the email files, and the layout checks.

The kit's onepager_template/render.py stays UNCHANGED and makes the PDF (we run it as a
command, `python render.py data.json out.pdf`, exactly as its README says). It can't be
imported: it reads sys.argv and renders as soon as it is loaded.

Because the page is a fixed A4 with no automatic overflow, long text would be cut off or
pushed under the footer. So before trusting the PDF, check_layout() renders the SAME
template in a headless browser and measures every section against the footer (CLAUDE.md
change 4: page content height vs A4, no element overlapping the footer, the message names
the section). check_one_page() then counts the PDF's pages.

Files written to output/<company>/:
    onepager.json   the JSON render.py reads (logo inline as a data: URL)
    onepager.pdf    the one-pager (kit render.py)
    onepager_preview.png  a picture of the same page, for the app's preview
    email.txt       To / Subject / body (markdown bold kept, as in the kit examples)
    email.eml       a real email: plain text + HTML (real bold) + the PDF attached
    next_step.ics   the agreed meeting as a calendar file, if the date was verified

Pipeline:  write → checks → THIS (render) → review in the app (preview + approve)

LIVE CHANGES:
    Where files go          → OUTPUT_DIR / folder_name().
    Meeting length in .ics  → MEETING_MINUTES.
    Layout tolerance        → TOLERANCE_PX.
"""
import base64
import datetime as dt
import json
import logging
import re
import subprocess
import sys
from email.message import EmailMessage
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from playwright.sync_api import sync_playwright
from pypdf import PdfReader

from common.config import PROJECT_ROOT

log = logging.getLogger(__name__)

KIT = PROJECT_ROOT / "data" / "onepager_template"
OUTPUT_DIR = PROJECT_ROOT / "output"
# ASSUMPTION (README): the call never says how long the demo is; the invite gets 60 minutes.
MEETING_MINUTES = 60
# Half a pixel of rounding is fine; more than that is real overlap.
TOLERANCE_PX = 1
# Measures, in the browser, where each section's content ends compared with the footer and the page.
# scrollHeight = the height the content NEEDS, even if its box was squeezed by the fixed page.
LAYOUT_JS = """() => {
  const page = document.querySelector('.page');
  const footer = page.querySelector('footer').getBoundingClientRect();
  const pageBox = page.getBoundingClientRect();
  // The kit's design: the footer's bottom sits exactly on the bottom margin (11 mm above the edge).
  const margin = pageBox.bottom - parseFloat(getComputedStyle(page).paddingBottom);
  const sections = [...page.querySelectorAll('h1, h2')].map(h => {
    const box = h.parentElement.getBoundingClientRect();
    return {name: h.textContent.trim(), bottom: box.top + h.parentElement.scrollHeight};
  });
  return {pageBottom: pageBox.bottom, margin: margin, footerTop: footer.top, footerBottom: footer.bottom,
          designedFooterTop: margin - footer.height, sections: sections};
}"""


def folder_name(company_short: str) -> str:
    """A safe folder name. Example: folder_name("Brandtwerk Software") -> "brandtwerk-software"."""
    return re.sub(r"[^a-z0-9]+", "-", company_short.lower().replace("ä", "ae").replace("ö", "oe")
                  .replace("ü", "ue").replace("ß", "ss")).strip("-")


def data_url(path: Path) -> str:
    """A file as a data: URL, as the kit's render.py does for its own images."""
    return "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()


def template_html(onepager: dict) -> str:
    """The one-pager HTML: the kit template filled the way the kit's render.py fills it.

    The only difference: the platform screenshot is the unpersonalised base image (render.py
    writes "Hi <name>!" onto it). It has the same size, so the layout is identical, and that is
    all this HTML is for (measuring). The PDF itself comes from the kit's render.py.
    Example: "Brandtwerk Software GmbH × Secfix" in template_html(onepager) -> True
    Called by: check_layout().
    """
    env = Environment(loader=FileSystemLoader(KIT), autoescape=select_autoescape())
    return env.get_template("onepager_template.html").render(
        **onepager, company_logo_src=onepager.get("company_logo"),
        platform_src=data_url(KIT / "platform_home_base.png"), logo_src=data_url(KIT / "secfix_logo.png"))


def check_layout(html: str, png_path: Path | None = None) -> dict:
    """Does everything fit on the A4 page, above the footer? Names the sections that don't.

    With png_path, it also saves a picture of the page (the app's preview: browsers won't show a
    PDF inside the app's sandboxed frame). Same browser, so no extra start-up time.

    The kit's own example puts the footer's bottom exactly on the 11 mm bottom margin. So:
    - a section overlapping the footer, or the footer pushed past the page edge → error
      (text would be hidden or spill onto page 2); the sections below where the footer is
      designed to start are named;
    - the footer pushed into the bottom margin but still on the page → warning (full page,
      nothing lost: the real Brandtwerk draft is 30 px into the 42 px margin).
    Returns: {"name": "onepager_fits_the_page", "ok", "level", "detail"}
    Example: FeinCore's first draft → error "the content is 57 px taller than the A4 page; 'Nächste
             Schritte' and 'Offene Fragen' end below the footer line: shorten them"
    Called by: run().
    """
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.emulate_media(media="print")             # measure the print layout, as the PDF uses
        page.set_content(html, wait_until="load")
        m = page.evaluate(LAYOUT_JS)
        if png_path:
            page.locator(".page").screenshot(path=str(png_path))
        browser.close()
    name = "onepager_fits_the_page"
    overlap = [s["name"] for s in m["sections"] if s["bottom"] > m["footerTop"] + TOLERANCE_PX]
    if overlap or m["footerBottom"] > m["pageBottom"] + TOLERANCE_PX:
        below = [s["name"] for s in m["sections"] if s["bottom"] > m["designedFooterTop"] + TOLERANCE_PX]
        parts = []
        if m["footerBottom"] > m["pageBottom"] + TOLERANCE_PX:
            parts.append(f"the content is {round(m['footerBottom'] - m['margin'])} px taller than the A4 page")
        if overlap:
            parts.append(f"{', '.join(repr(n) for n in overlap)} overlap the footer")
        parts.append(f"{' and '.join(repr(n) for n in below or overlap)} end below the footer line: shorten them")
        return {"name": name, "ok": False, "level": "error", "detail": "; ".join(parts)}
    if m["footerBottom"] > m["margin"] + TOLERANCE_PX:
        return {"name": name, "ok": False, "level": "warning",
                "detail": f"the page is full: the footer sits {round(m['footerBottom'] - m['margin'])} px into "
                          "the bottom margin (nothing is cut off; shorter text would look calmer)"}
    return {"name": name, "ok": True, "level": "error", "detail": "OK"}


def render_pdf(json_path: Path, pdf_path: Path) -> str | None:
    """Run the kit's render.py, unchanged. Returns None on success, else a plain message.

    Example: render_pdf(Path("output/x/onepager.json"), Path("output/x/onepager.pdf")) -> None
    Called by: run().
    """
    # sys.executable = this same Python (the .venv), so render.py finds jinja2/playwright/pillow.
    done = subprocess.run([sys.executable, str(KIT / "render.py"), str(json_path), str(pdf_path)],
                          capture_output=True, text=True)
    if done.returncode != 0:
        log.error("render.py failed: %s", done.stderr[-500:])
        return "The PDF couldn't be created. Try again; if it happens again, tell your GTM engineer."
    return None


def check_one_page(pdf_path: Path) -> dict:
    """The PDF has exactly 1 page (followup_brief.md: "max. one page")."""
    pages = len(PdfReader(pdf_path).pages)
    return {"name": "onepager_is_one_page", "ok": pages == 1, "level": "error",
            "detail": "1 page" if pages == 1 else f"{pages} pages: shorten the text"}


def email_html(body: str) -> str:
    """The email body as simple HTML: **bold** → <b>, lines and bullets kept.

    Example: email_html("**Next step:** demo") -> "<p><b>Next step:</b> demo</p>"
    Called by: write_email_files().
    """
    paragraphs = []
    for block in body.split("\n\n"):
        lines = block.splitlines()
        # Escape &, < and > first, so a "<" in the text can't become HTML.
        safe = lambda t: re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>",
                                t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))
        bullets = [line[2:] for line in lines if line.startswith("- ")]
        rest = [line for line in lines if not line.startswith("- ")]
        html = "<br>".join(safe(line) for line in rest)
        if bullets:
            html += "<ul>" + "".join(f"<li>{safe(b)}</li>" for b in bullets) + "</ul>"
        paragraphs.append(f"<p>{html}</p>" if not bullets else html)
    return "".join(paragraphs)


def write_email_files(email: dict, ae: dict, folder: Path, pdf_path: Path | None) -> list[Path]:
    """email.txt (as the kit shows it) and email.eml (ready to open in a mail program).

    Example: write_email_files(email, {"name": "Lena Vogt", "email": "lena@secfix.example"}, folder, pdf)
             -> [folder/"email.txt", folder/"email.eml"]
    Called by: run().
    """
    txt = folder / "email.txt"
    txt.write_text(email["text"])
    message = EmailMessage()
    message["From"] = f"{ae['name']} <{ae['email']}>"
    message["To"] = ", ".join(email["to"])
    message["Subject"] = email["subject"]
    message.set_content(email["body"].replace("**", ""))          # plain text: no markdown stars
    message.add_alternative(email_html(email["body"]), subtype="html")
    if pdf_path and pdf_path.exists():
        message.add_attachment(pdf_path.read_bytes(), maintype="application", subtype="pdf",
                               filename=pdf_path.name)
    eml = folder / "email.eml"
    eml.write_bytes(message.as_bytes())
    return [txt, eml]


def write_ics(step: dict, title: str, email: dict, ae: dict, folder: Path) -> Path | None:
    """A calendar file for the agreed meeting (the AE promised to send the invite).

    Example: write_ics({"date": date(2026, 3, 12), "time": "10:00", "status": "ok"}, "Demo …", …)
             -> folder/"next_step.ics" (Thu 12 March 2026, 10:00–11:00)
    Edge cases: no verified date or no time → no file (the AE sets it up by hand).
    Called by: run().
    """
    if step["status"] != "ok" or not step["time"]:
        return None
    start = dt.datetime.combine(step["date"], dt.time.fromisoformat(step["time"]))
    end = start + dt.timedelta(minutes=MEETING_MINUTES)
    stamp = lambda t: t.strftime("%Y%m%dT%H%M%S")      # "20260312T100000", local time as said in the call
    attendees = [f"ATTENDEE;CN={to.split(' <')[0]}:mailto:{to.split('<')[1].rstrip('>')}" for to in email["to"]]
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Secfix//follow-up tool//EN", "BEGIN:VEVENT",
             f"UID:{stamp(start)}-{folder.name}@secfix.example", f"DTSTAMP:{stamp(dt.datetime.now())}",
             f"DTSTART:{stamp(start)}", f"DTEND:{stamp(end)}", f"SUMMARY:{title}",
             f"ORGANIZER;CN={ae['name']}:mailto:{ae['email']}", *attendees, "END:VEVENT", "END:VCALENDAR"]
    path = folder / "next_step.ics"
    path.write_text("\r\n".join(lines) + "\r\n")           # the calendar format wants CRLF line ends
    return path


def run(written: dict, dated: dict, folder: Path | None = None) -> dict:
    """Write every output file for one draft and run the two layout checks.

    Args:
        written: from write.run() (email, onepager).
        dated: from dates.run() (the verified next-step date for the .ics).
        folder: where to write (default output/<company-short>/).
    Returns:
        {"folder", "files": {name: path}, "checks": [fits the page, 1 page], "problem": message | None}
    Example: run(brandtwerk_written, dated)["files"]["pdf"] -> output/brandtwerk-software/onepager.pdf
    Edge cases: the PDF fails → a plain message, the email files are still written.
    Called by: followup/pipeline.py, followup/app.py (preview + approve).
    """
    onepager = written["onepager"]
    folder = folder or OUTPUT_DIR / folder_name(onepager["company_short"])
    folder.mkdir(parents=True, exist_ok=True)
    json_path, pdf_path = folder / "onepager.json", folder / "onepager.pdf"
    json_path.write_text(json.dumps(onepager, ensure_ascii=False, indent=2))

    png_path = folder / "onepager_preview.png"
    checks = [check_layout(template_html(onepager), png_path)]
    problem = render_pdf(json_path, pdf_path)
    if problem is None:
        checks.append(check_one_page(pdf_path))
    files = {"json": json_path, "pdf": pdf_path if problem is None else None, "png": png_path}
    files["txt"], files["eml"] = write_email_files(written["email"], onepager["ae"], folder, files["pdf"])
    title = onepager["next_steps"][0]["what"] if onepager["next_steps"] else "Next step"
    files["ics"] = write_ics(dated["next_step"], title, written["email"], onepager["ae"], folder)
    log.info("render: %s, checks %s", folder, ", ".join(f"{c['name']}={'ok' if c['ok'] else c['detail']}" for c in checks))
    return {"folder": folder, "files": files, "checks": checks, "problem": problem}
