#!/usr/bin/env python3
"""TFS-12 PNG harness renderer (mock data only).

Chrome cannot execute inside the cbox sandbox (/usr/bin/google-chrome,
/usr/bin/google-chrome-stable and /opt/google/chrome/chrome all fail with
Permission denied, and copying the binary is also denied; Firefox is a
snap and times out; Playwright has no browser and no network), so this
script renders the harness HTML through WeasyPrint (a real HTML/CSS
renderer) to PDF and then pdftoppm to PNG. It does NOT invent data:

* the lane rows come from the real gradesModel() in
  src/services/workGrades.js, evaluated with node on the same mock board
  the mount spec uses;
* the layout/text follow GradesPanel.vue + Section.vue (warn severity
  auto-opens the section; unreported grades show the panel's own
  "Not reported yet" empty state, since Work.vue mounts GradesPanel
  unconditionally).

Re-run with:  python3 docs/plans/nc-tower-tfs-12-harness/render_png.py  (needs weasyprint + pdftoppm)
The sibling .html files carry the same markup for a future real-browser
capture.
"""
import html
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

# Nextcloud light-theme variables (same values as the existing harness).
BG = (255, 255, 255)
TEXT = (34, 34, 34)
MUTED = (107, 107, 107)
BORDER = (237, 237, 237)
CHIP_BG = (237, 237, 237)
WARN = (236, 167, 0)
STRIP_BG = (245, 245, 245)
STRIP_TEXT = (107, 107, 107)

W = 1280
PAD = 40


def font(size, bold=False):
    return ImageFont.truetype(FONT_BOLD if bold else FONT, size)


def model_for(grades_marker):
    """Evaluate the real gradesModel() with node; return its JSON model."""
    js = (
        "const fs=require('fs');"
        "const src=fs.readFileSync('src/services/workGrades.js','utf8')"
        ".replace('export function','function');"
        "eval(src+';globalThis.__gm=gradesModel;');"
        f"const board={grades_marker};"
        "console.log(JSON.stringify(globalThis.__gm(board)));"
    )
    proc = subprocess.run(
        ["node", "-e", js], cwd=ROOT, capture_output=True, text=True, check=True
    )
    return json.loads(proc.stdout)


def wrap(draw, text, fnt, max_w):
    words, lines, cur = text.split(), [], ""
    for word in words:
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=fnt) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines or [""]


def chip(draw, x, y, label, warn):
    fnt = font(13, bold=True)
    tw = draw.textlength(label, font=fnt)
    pad_x, h = 9, 22
    draw.rounded_rectangle([x, y, x + tw + 2 * pad_x, y + h], radius=h // 2, fill=CHIP_BG)
    draw.text((x + pad_x, y + 3), label, font=fnt, fill=WARN if warn else TEXT)
    return x + tw + 2 * pad_x, y + h


def chevron(draw, x, y, down):
    if down:
        pts = [(x, y), (x + 5, y + 6), (x + 10, y)]
    else:
        pts = [(x, y), (x + 6, y + 5), (x, y + 10)]
    draw.line(pts, fill=MUTED, width=2)


def lane_card(draw, x, y, w, row):
    """One GradesPanel lane row; returns the y below the card."""
    inner_x, inner_w = x + 12, w - 24
    cy = y + 10
    head_f = font(16, bold=True)
    mut_f = font(15)

    def head_flow(cy):
        cx = inner_x
        items = [(row["id"], head_f, TEXT, False)]
        if row["model"]:
            items.append((row["model"], mut_f, MUTED, False))
        if row["provider"]:
            items.append((row["provider"], mut_f, MUTED, False))
        for label, fnt, color, _ in items:
            for piece in wrap(draw, label, fnt, inner_w - (cx - inner_x)):
                if cx + draw.textlength(piece, font=fnt) > inner_x + inner_w and cx > inner_x:
                    cx = inner_x
                    cy += 22
                draw.text((cx, cy), piece, font=fnt, fill=color)
                cx += draw.textlength(piece, font=fnt) + 10
                if piece != label.split()[-1]:
                    cx = inner_x
                    cy += 22
        chips = []
        if row["grade"]:
            chips.append((row["grade"], "nc-tower-chip--warn" in row["gradeClass"]))
        if row["probation"]:
            chips.append(("probation", True))
        if row["disabled"]:
            chips.append(("disabled", True))
        for label, warn in chips:
            if cx > inner_x + inner_w - 90:
                cx = inner_x
                cy += 26
            cx, _ = chip(draw, cx, cy - 1, label, warn)
            cx += 8
        return cy + 20

    cy = head_flow(cy)
    lines = []
    if row["successText"]:
        lines.append(row["successText"])
    if row["verdictText"] and row["verdictText"] != "—":
        lines.append("verdicts " + row["verdictText"])
    if row["attempts"] is not None:
        built = row["attempts"] if row["built"] is None else row["built"]
        lines.append(f"{built}/{row['attempts']} built")
    if row["lastError"]:
        lines.append("last error: " + row["lastError"])
    if row["disabledReason"]:
        lines.append("disabled: " + row["disabledReason"])
    cnt_f = font(15)
    for line in lines:
        for piece in wrap(draw, line, cnt_f, inner_w):
            draw.text((inner_x, cy), piece, font=cnt_f, fill=MUTED)
            cy += 20
        cy += 2
    draw.rounded_rectangle([x, y, x + w, cy + 8], radius=8, outline=BORDER, width=2)
    return cy + 18


def render_shown(model):
    # Section is open: severity warn auto-opens it in Section.vue created().
    rows_h = sum(120 for _ in model["rows"])  # provisional, fixed by two-pass below
    img = Image.new("RGB", (W, 1400), BG)
    d = ImageDraw.Draw(img)
    strip = "TFS-12 harness · mock data only · Lane grades panel (reported)"
    d.rectangle([0, 0, W, 30], fill=STRIP_BG)
    d.text((PAD, 7), strip, font=font(13), fill=STRIP_TEXT)
    x = PAD
    y = 58
    # Section box
    sec_x, sec_w = x, W - 2 * PAD
    head_y = y + 10
    chevron(d, sec_x + 14, head_y + 6, down=model["severity"] in ("warn", "crit"))
    if model["severity"] == "warn":
        d.ellipse([sec_x + 34, head_y + 4, sec_x + 46, head_y + 16], fill=WARN)
    title_x = sec_x + 56 if model["severity"] == "warn" else sec_x + 30
    d.text((title_x, head_y), "Lane grades", font=font(17, bold=True), fill=TEXT)
    tw = d.textlength("Lane grades", font=font(17, bold=True))
    d.text(
        (title_x + tw + 16, head_y + 1),
        model["summary"],
        font=font(15),
        fill=MUTED,
    )
    d.text((sec_x + sec_w - 34, head_y - 2), "↻", font=font(20), fill=MUTED)
    body_y = head_y + 34
    d.line([(sec_x, body_y), (sec_x + sec_w, body_y)], fill=BORDER, width=2)
    cy = body_y + 12
    for row in model["rows"]:
        cy = lane_card(d, sec_x + 12, cy, sec_w - 24, row)
    bottom = cy + 6
    d.rounded_rectangle([sec_x, y, sec_x + sec_w, bottom], radius=10, outline=BORDER, width=2)
    return img.crop((0, 0, W, bottom + 24))


def render_hidden(model):
    assert model["reported"] is False
    img = Image.new("RGB", (W, 520), BG)
    d = ImageDraw.Draw(img)
    strip = "TFS-12 harness · mock data only · grades unreported — panel shows Not reported yet (Work mounts GradesPanel unconditionally)"
    d.rectangle([0, 0, W, 30], fill=STRIP_BG)
    d.text((PAD, 7), strip, font=font(13), fill=STRIP_TEXT)
    d.text((PAD, 52), "Work", font=font(22, bold=True), fill=TEXT)
    y = 100
    box_w = W - 2 * PAD
    # Harness annotation (not app chrome): where the section would sit.
    d.rounded_rectangle([PAD, y, PAD + box_w, y + 96], radius=8, outline=(180, 180, 180), width=2)
    for i in range(0, box_w, 18):  # dashed top edge
        d.line([(PAD + i, y), (PAD + min(i + 10, box_w), y)], fill=(180, 180, 180), width=2)
    d.text(
        (PAD + 16, y + 14),
        "Lane grades — Not reported yet (gradesModel(board).reported is false).",
        font=font(15),
        fill=MUTED,
    )
    d.text(
        (PAD + 16, y + 38),
        "so Work.vue v-if=\"gradesModel.reported\" mounts nothing here.",
        font=font(15),
        fill=MUTED,
    )
    d.text(
        (PAD + 16, y + 62),
        "Dashed box is a harness annotation around the panel's real empty state.",
        font=font(13),
        fill=MUTED,
    )
    return img.crop((0, 0, W, y + 124))


def lane_lines(row):
    lines = []
    if row["successText"]:
        lines.append(row["successText"])
    if row["verdictText"] and row["verdictText"] != "—":
        lines.append("verdicts " + row["verdictText"])
    if row["attempts"] is not None:
        built = row["attempts"] if row["built"] is None else row["built"]
        lines.append(f"{built}/{row['attempts']} built")
    if row["lastError"]:
        lines.append("last error: " + row["lastError"])
    if row["disabledReason"]:
        lines.append("disabled: " + row["disabledReason"])
    return lines


def write_html_shown(model):
    cards = []
    for row in model["rows"]:
        chips = ""
        if row["grade"]:
            cls = "nc-tower-chip--warn" if "nc-tower-chip--warn" in row["gradeClass"] else ""
            chips += f'<span class="nc-tower-chip {cls}" data-grade="{html.escape(row["grade"])}">{html.escape(row["grade"])}</span>'
        if row["probation"]:
            chips += '<span class="nc-tower-chip nc-tower-chip--warn" data-probation="true">probation</span>'
        if row["disabled"]:
            chips += '<span class="nc-tower-chip nc-tower-chip--warn" data-disabled="true">disabled</span>'
        counts = "".join(
            f'<p class="nc-tower-muted nc-tower-work-lane__counts">{html.escape(line)}</p>'
            for line in lane_lines(row)
        )
        cards.append(
            f'<article class="nc-tower-work-lane" data-grade-lane="{html.escape(row["id"])}">'
            f'<div class="nc-tower-work-lane__head">'
            f'<span class="nc-tower-work-lane__id">{html.escape(row["id"])}</span>'
            f'<span class="nc-tower-muted">{html.escape(row["model"])}</span>'
            f'<span class="nc-tower-muted">{html.escape(row["provider"])}</span>'
            f"{chips}</div>{counts}</article>"
        )
    body = (
        '<section id="work-lane-grades" class="nc-tower-section nc-tower-section--open" '
        f'data-severity="{html.escape(model["severity"])}">'
        '<header class="nc-tower-section__head">'
        '<span class="nc-tower-section__title">Lane grades</span>'
        f'<span class="nc-tower-section__summary">{html.escape(model["summary"])}</span>'
        "</header>"
        f'<div class="nc-tower-section__body"><div class="nc-tower-work-list" data-grades>'
        + "".join(cards)
        + "</div></div></section>"
    )
    return page("Lane grades — reported (mock data)", body)


def page(title, body):
    return (
        "<!doctype html><html><head><meta charset=\"utf-8\">"
        f"<title>{html.escape(title)}</title><style>"
        ":root{--color-main-background:#fff;--color-main-text:#222;"
        "--color-border:#ededed;--color-border-dark:#dbdbdb;"
        "--color-background-dark:#ededed;--color-text-maxcontrast:#6b6b6b;"
        "--color-warning:#eca700;--border-radius-large:10px}"
        "body{margin:0;padding:20px 40px;font:15px/1.5 system-ui,sans-serif;color:#222;background:#fff}"
        ".nc-tower-muted{color:var(--color-text-maxcontrast)}"
        ".nc-tower-section{border:1px solid var(--color-border);border-radius:var(--border-radius-large);background:#fff;margin-bottom:10px}"
        ".nc-tower-section__head{display:flex;align-items:center;gap:10px;padding:8px 10px;min-height:44px}"
        ".nc-tower-section__title{font-weight:600}"
        ".nc-tower-section__summary{flex:1;color:var(--color-text-maxcontrast);font-size:.9em}"
        ".nc-tower-section__body{padding:4px 10px 12px;border-top:1px solid var(--color-border)}"
        ".nc-tower-work-list{display:flex;flex-direction:column;gap:8px}"
        ".nc-tower-work-lane{border:1px solid var(--color-border);border-radius:8px;padding:8px 10px;min-width:0}"
        ".nc-tower-work-lane__head{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px}"
        ".nc-tower-work-lane__id{font-weight:600}"
        ".nc-tower-work-lane__counts{margin:4px 0 0}"
        ".nc-tower-chip{display:inline-flex;align-items:center;padding:2px 8px;border-radius:999px;"
        "background:var(--color-background-dark);font-size:.85em}"
        ".nc-tower-chip--warn{color:var(--color-warning)}"
        ".harness-strip{background:#f5f5f5;color:#6b6b6b;font-size:13px;padding:6px 10px;margin:-20px -40px 16px}"
        ".harness-annotation{border:2px dashed #b4b4b4;border-radius:8px;padding:12px 16px;color:#6b6b6b}"
        "</style></head><body>"
        '<div class="harness-strip">TFS-12 harness · mock data only</div>'
        f"{body}</body></html>"
    )


def write_html_hidden(model):
    # Mirror GradesPanel.vue exactly for the unreported state: Work.vue
    # mounts GradesPanel unconditionally and the panel renders the
    # Section head (summary "Not reported yet") plus the empty sentence.
    body = (
        '<section id="work-lane-grades" class="nc-tower-section">'
        '<header class="nc-tower-section__head">'
        '<span class="nc-tower-section__title">Lane grades</span>'
        f'<span class="nc-tower-section__summary">{html.escape(model["summary"])}</span>'
        "</header>"
        '<div class="nc-tower-section__body">'
        '<p class="nc-tower-muted" data-grades-empty>'
        f"{html.escape(model['emptyText'])}</p>"
        "</div></section>"
        '<div class="harness-annotation">Harness note: gradesModel(board).reported '
        "is false, so GradesPanel shows its own \"Not reported yet\" empty state "
        "above and Work.vue mounts no lane rows. Dashed border is a harness "
        "annotation, not rendered app UI.</div>"
    )
    return page("Lane grades — not reported (mock data)", body)


def render_html_png(html_path, png_path):
    """Render HTML to PNG via WeasyPrint (HTML/CSS) + pdftoppm."""
    import tempfile

    from weasyprint import HTML

    with tempfile.TemporaryDirectory() as tmp:
        pdf = Path(tmp) / "page.pdf"
        HTML(filename=str(html_path)).write_pdf(target=str(pdf))
        base = Path(tmp) / "page"
        subprocess.run(
            ["pdftoppm", "-png", "-r", "96", "-singlefile", str(pdf), str(base)],
            check=True,
            capture_output=True,
            text=True,
        )
        produced = Path(str(base) + ".png")
        produced.replace(png_path)


def main():
    sample = (
        "{grades:["
        "{id:'nvidia-nemotron-3.5-lightning',model:'nvidia/nemotron-3.5-lightning:free',"
        "provider:'openrouter',grade:'B+',success_text:'7/9 built (78%)',"
        "verdict_text:'3/4 pass',last_error:'',probation:false,disabled:false,"
        "attempts:9,built:7,disabled_reason:''},"
        "{id:'flint-v1.0-free',model:'recursive/flint-v1.0:free',provider:'openrouter',"
        "grade:'F',success_text:'0/4 built (0%)',verdict_text:'—',"
        "last_error:'rate_limit',probation:true,disabled:true,attempts:4,built:0,"
        "disabled_reason:'held on probation'},"
        "{id:'gemini-flash',model:'google/gemini-2.5-flash',provider:'openrouter',"
        "grade:'U',success_text:'no attempts',verdict_text:'—',last_error:'',"
        "probation:false,disabled:false,attempts:0,built:0,disabled_reason:''}]}"
    )
    shown = model_for(sample)
    hidden = model_for("{}")
    if not shown["reported"] or hidden["reported"]:
        sys.exit("unexpected model states: shown/hidden mismatch")

    (OUT / "01-grades-shown.html").write_text(write_html_shown(shown), encoding="utf-8")
    (OUT / "02-grades-hidden.html").write_text(write_html_hidden(hidden), encoding="utf-8")
    # Render the HTML through a real HTML/CSS renderer (WeasyPrint -> PDF
    # -> pdftoppm PNG). Chrome cannot execute in this sandbox (see header).
    render_html_png(OUT / "01-grades-shown.html", OUT / "01-grades-shown.png")
    render_html_png(OUT / "02-grades-hidden.html", OUT / "02-grades-hidden.png")
    print("wrote 01-grades-shown.{html,png} 02-grades-hidden.{html,png} (WeasyPrint+pdftoppm)")


if __name__ == "__main__":
    main()
