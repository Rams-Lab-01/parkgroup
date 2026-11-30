"""Build the Park Residency reconciliation dashboard from the generated CSVs.

Reads deliverables/01_raw_pdf_inventory.csv, 02_odoo_inventory.csv and
03_comparison.csv; writes deliverables/05_dashboard.html.

Palette: dataviz reference instance, validated with scripts/validate_palette.js
  light  surface #f8fafc : #2a78d6/#eb6834 and #2a78d6/#e34948 -> ALL CHECKS PASS
  dark   surface #141b2d : #3987e5/#d95926 and #3987e5/#e66767 -> ALL CHECKS PASS
"""

import csv
import html
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "deliverables"

D0 = Decimal("0")


def has(flags, *names):
    """Exact flag-token match - substring matching conflates PRICE_DIFF with SOLD_PRICE_DIFF."""
    toks = set(flags.split(";")) if flags else set()
    return any(n in toks for n in names)


def D(s):
    return Decimal(s) if s not in ("", None) else D0


def aed(v, dp=2):
    return f"{v:,.{dp}f}"


def load():
    raw = [r for r in csv.DictReader((OUT / "01_raw_pdf_inventory.csv").open(encoding="utf-8-sig"))
           if r.get("unit") and r["unit"] != "TOTAL"]
    odoo = list(csv.DictReader((OUT / "02_odoo_inventory.csv").open(encoding="utf-8-sig")))
    comp = list(csv.DictReader((OUT / "03_comparison.csv").open(encoding="utf-8-sig")))
    return raw, odoo, comp


def floor_of(unit):
    return str(unit)[0]


def build():
    raw, odoo, comp = load()
    by_unit = {r["unit"]: r for r in comp}

    # ---- aggregates
    pdf_amt = sum(D(r["amount"]) for r in raw)
    odoo_price = sum(D(r["price"]) for r in odoo)
    gap = odoo_price - pdf_amt

    pdf_sold_sp = [D(r["pdf_sold_price"]) for r in comp if r["pdf_sold_price"]]
    matched_sold = [r for r in comp if r["pdf_status"] == "SOLD"
                    and r["pdf_sold_price"] and r["odoo_sale_price"]]
    pdf_sold_sum = sum(D(r["pdf_sold_price"]) for r in matched_sold)
    odoo_sold_sum = sum(D(r["odoo_sale_price"]) for r in matched_sold)
    # The PDF's footer total counts its Sold Price column, which includes unit 510 -
    # a unit the PDF itself lists as Available.
    footer_rows = [r for r in comp if r["pdf_sold_price"]]
    pdf_footer_total = sum(D(r["pdf_sold_price"]) for r in footer_rows)
    odoo_footer_total = sum(D(r["odoo_sale_price"]) for r in footer_rows if r["odoo_sale_price"])
    sold_no_price = [r["unit"] for r in comp
                     if r["pdf_status"] == "SOLD" and not r["pdf_sold_price"]]
    avail_priced = [r["unit"] for r in comp
                    if r["pdf_status"] == "Available" and r["pdf_sold_price"]]

    price_diffs = [(r, float(D(r["price_diff"]))) for r in comp
                  if has(r["flags"], "PRICE_DIFF_BIG", "PRICE_DIFF_ROUND")]
    price_diffs.sort(key=lambda t: t[0]["unit"])
    total_abs_price_diff = sum(abs(d) for _, d in price_diffs)
    big_price = [(r, d) for r, d in price_diffs if has(r["flags"], "PRICE_DIFF_BIG")]

    sold_price_diffs = [(r, D(r["sold_price_diff"])) for r in comp
                      if has(r["flags"], "SOLD_PRICE_DIFF_BIG", "SOLD_PRICE_DIFF_ROUND")]
    sold_price_diffs.sort(key=lambda t: t[0]["unit"])

    status_mm = [r for r in comp if r["status_match"] not in ("", "match")]
    no_contract = [r for r in comp if has(r["flags"], "SOLD_WITHOUT_CONTRACT")]
    multi = [r for r in comp if has(r["flags"], "MULTIPLE_CONTRACTS")]
    area_mm = [r for r in comp if has(r["flags"], "AREA_DIFF")]
    type_mm = [r for r in comp if has(r["flags"], "TYPE_MISMATCH")]

    pdf_sold = sum(1 for r in raw if r["status"] == "SOLD")
    pdf_avail = len(raw) - pdf_sold
    odoo_sold = sum(1 for r in odoo if r["state"] == "sold")
    odoo_booked = sum(1 for r in odoo if r["state"] == "booked")
    odoo_avail = sum(1 for r in odoo if r["state"] == "available")

    # ---- per-floor sold counts, PDF vs Odoo
    floors = sorted({floor_of(r["unit"]) for r in comp})
    floor_pdf = defaultdict(int)
    floor_odoo = defaultdict(int)
    for r in comp:
        f = floor_of(r["unit"])
        if r["pdf_status"] == "SOLD":
            floor_pdf[f] += 1
        if r["odoo_state"] in ("sold", "booked"):
            floor_odoo[f] += 1

    # ---- table rows: every flagged unit
    flagged = [r for r in comp if r["flags"]]
    flagged.sort(key=lambda r: r["unit"])

    def badge(flags):
        if has(flags, "STATUS_MISMATCH"):
            return ("critical", "&#9679;", "Status conflict")
        if has(flags, "SOLD_WITHOUT_CONTRACT"):
            return ("serious", "&#9679;", "Sold, no contract")
        if has(flags, "MULTIPLE_CONTRACTS"):
            return ("serious", "&#9679;", "Multiple contracts")
        if has(flags, "PRICE_DIFF_BIG"):
            return ("warning", "&#9679;", "Price differs")
        if has(flags, "SOLD_PRICE_DIFF_BIG"):
            return ("critical", "&#9679;", "Sold price differs")
        if has(flags, "PRICE_DIFF_ROUND", "SOLD_PRICE_DIFF_ROUND"):
            return ("warning", "&#9679;", "Rounding difference")
        if has(flags, "AREA_DIFF"):
            return ("warning", "&#9679;", "Area differs")
        return ("good", "&#9679;", "OK")

    # ================= chart A : diverging bar, list-price difference per unit
    pad_l, pad_r, pad_t, pad_b = 112, 112, 14, 34
    row_h, gap_px = 26, 8
    W = 900
    plot_w = W - pad_l - pad_r
    max_abs = float(max(abs(d) for _, d in price_diffs)) if price_diffs else 1.0
    zero_x = pad_l + plot_w / 2
    scale = (plot_w / 2 - 8) / max_abs
    H = pad_t + len(price_diffs) * (row_h + gap_px) - gap_px + pad_b

    def bar_y(i):
        return pad_t + i * (row_h + gap_px)

    def axis_fmt(v):
        return f"{v / 1000:,.0f}k" if abs(v) >= 1000 else f"{v:,.0f}"

    a = [f'<svg viewBox="0 0 {W} {H}" class="chart" role="img" '
         f'aria-label="List price difference per unit, PDF amount minus Odoo price">']
    # gridlines
    ticks = 3
    for t in range(-ticks, ticks + 1):
        x = zero_x + t * (plot_w / 2) / ticks
        a.append(f'<line class="grid" x1="{x:.1f}" y1="{pad_t - 4}" x2="{x:.1f}" y2="{H - pad_b + 4}"/>')
        val = max_abs * t / ticks
        a.append(f'<text class="tick" x="{x:.1f}" y="{H - pad_b + 18}" text-anchor="middle">'
                 f'{axis_fmt(val)}</text>')
    a.append(f'<line class="axis" x1="{zero_x:.1f}" y1="{pad_t - 4}" x2="{zero_x:.1f}" y2="{H - pad_b + 4}"/>')
    for i, (r, d) in enumerate(price_diffs):
        y = bar_y(i)
        h = row_h
        w = abs(d) * scale
        x = zero_x if d >= 0 else zero_x - w
        cls = "pos" if d > 0 else "neg"
        lbl = f'{d:+,.2f}'
        a.append(f'<g class="bar" data-tip="{html.escape(r["unit"])} | PDF {html.escape(r["pdf_amount"])} | '
                 f'Odoo {html.escape(r["odoo_price"])} | diff {lbl}">')
        a.append(f'<rect x="{x:.1f}" y="{y}" width="{max(w, 2):.1f}" height="{h}" rx="4" class="bar-{cls}"/>')
        a.append(f'<text class="blabel" x="{pad_l - 10}" y="{y + h / 2 + 4:.1f}" text-anchor="end">'
                 f'{html.escape(r["unit"])}</text>')
        # Long bars carry the label inside (white on the fill); short bars outside.
        if w >= 92:
            a.append(f'<text class="bin" x="{x + w - 8:.1f}" y="{y + h / 2 + 4:.1f}" text-anchor="end">{lbl}</text>')
        elif d >= 0:
            a.append(f'<text class="bval" x="{x + w + 8:.1f}" y="{y + h / 2 + 4:.1f}">{lbl}</text>')
        else:
            a.append(f'<text class="bval" x="{x - 8:.1f}" y="{y + h / 2 + 4:.1f}" text-anchor="end">{lbl}</text>')
        a.append('</g>')
    a.append('</svg>')

    # ================= chart B : grouped bar, SOLD count per floor
    bw, bgap = 46, 22
    bpad_l, bpad_b, bpad_t = 46, 46, 26
    bw_total = len(floors) * (2 * bw + bgap) + bgap
    BH = 230
    maxv = max(max(floor_pdf.values()), max(floor_odoo.values()), 1)
    bscale = (BH - bpad_t - bpad_b) / maxv
    B = [f'<svg viewBox="0 0 {bw_total} {BH}" class="chart" role="img" '
         f'aria-label="Units sold per floor, PDF versus Odoo">']
    step = max(1, -(-maxv // 6))
    for t in range(0, maxv + 1, step):
        y = BH - bpad_b - t * bscale
        B.append(f'<line class="grid" x1="{bpad_l - 8}" y1="{y:.1f}" x2="{bw_total}" y2="{y:.1f}"/>')
        B.append(f'<text class="tick" x="{bpad_l - 14}" y="{y + 4:.1f}" text-anchor="end">{t}</text>')
    for i, f in enumerate(floors):
        x0 = bpad_l + bgap + i * (2 * bw + bgap)
        for k, (val, cls, nm) in enumerate([
                (floor_pdf[f], "s-pdf", "PDF"),
                (floor_odoo[f], "s-odoo", "Odoo")]):
            x = x0 + k * bw
            y = BH - bpad_b - val * bscale
            h = max(val * bscale, 0)
            B.append(f'<g class="bar" data-tip="Floor {f} &middot; {nm} &middot; {val} units">')
            if val > 0:
                B.append(f'<rect x="{x}" y="{y:.1f}" width="{bw - 2}" height="{h:.1f}" rx="4" class="bar-{cls}"/>')
            B.append(f'<text class="bval" x="{x + (bw - 2) / 2:.1f}" y="{y - 7:.1f}" text-anchor="middle">{val}</text>')
            B.append('</g>')
        B.append(f'<text class="blabel" x="{x0 + bw - 1:.1f}" y="{BH - bpad_b + 20}" text-anchor="middle">Floor {f}</text>')
    B.append('</svg>')

    # ================= table
    trs = []
    for r in flagged:
        role, icon, label = badge(r["flags"])

        def dl(v):
            return html.escape(v) if v else "&mdash;"

        def num(v):
            if not v:
                return "&mdash;"
            try:
                return f"{float(v):,.2f}"
            except ValueError:
                return html.escape(v)

        contracts = html.escape(r["contracts"]).replace("; ", "<br>") if r["contracts"] else "&mdash;"
        note = html.escape(r["pdf_notes"]) if r["pdf_notes"] else ""
        trs.append(
            f'<tr><td class="u">{html.escape(r["unit"])}</td>'
            f'<td class="n">{num(r["pdf_amount"])}</td>'
            f'<td class="n">{num(r["odoo_price"])}</td>'
            f'<td class="n">{num(r["price_diff"])}</td>'
            f'<td>{dl(r["pdf_status"])}</td>'
            f'<td>{dl(r["odoo_state"])}</td>'
            f'<td class="n">{num(r["pdf_sold_price"])}</td>'
            f'<td class="n">{num(r["odoo_sale_price"])}</td>'
            f'<td class="n">{num(r["sold_price_diff"])}</td>'
            f'<td class="ct">{contracts}</td>'
            f'<td><span class="badge badge-{role}">{icon} {label}</span></td>'
            f'<td class="note">{note}</td></tr>')

    # ================= html
    def tile(label, value, sub, tone=""):
        return (f'<div class="tile"><div class="t-label">{label}</div>'
                f'<div class="t-value {tone}">{value}</div>'
                f'<div class="t-sub">{sub}</div></div>')

    legend_a = ('<span class="lg"><i class="sw pos"></i>PDF Amount higher than Odoo</span>'
                '<span class="lg"><i class="sw neg"></i>Odoo price higher than PDF</span>')
    legend_b = ('<span class="lg"><i class="sw s-pdf"></i>PDF &mdash; marked SOLD</span>'
                '<span class="lg"><i class="sw s-odoo"></i>Odoo &mdash; sold / booked</span>')

    doc = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Park Residency &mdash; PDF inventory vs Odoo reconciliation</title>
<style>
  :root {{
    color-scheme: light;
    --page:        #eef2f7;
    --surface:     #f8fafc;
    --panel:       #ffffff;
    --brand:       #203068;
    --accent:      #38bdf8;
    --text-primary:#0b0b0b;
    --text-secondary:#52514e;
    --muted:       #898781;
    --grid:        #e1e0d9;
    --axis:        #c3c2b7;
    --border:      rgba(11,11,11,0.10);
    --series-1:    #2a78d6;
    --series-2:    #eb6834;
    --pos:         #2a78d6;
    --neg:         #e34948;
    --neutral:     #f0efec;
    --good:        #0ca30c;
    --warning:     #fab219;
    --serious:     #ec835a;
    --critical:    #d03b3b;
  }}
  @media (prefers-color-scheme: dark) {{
    :root:where(:not([data-theme="light"])) {{
      color-scheme: dark;
      --page:        #0b1020;
      --surface:     #141b2d;
      --panel:       #1b2338;
      --brand:       #8fb4ff;
      --accent:      #38bdf8;
      --text-primary:#f0efec;
      --text-secondary:#c3c2b7;
      --muted:       #898781;
      --grid:        #2c3346;
      --axis:        #383835;
      --border:      rgba(255,255,255,0.12);
      --series-1:    #3987e5;
      --series-2:    #d95926;
      --pos:         #3987e5;
      --neg:         #e66767;
      --neutral:     #383835;
    }}
  }}
  :root[data-theme="dark"] {{
    color-scheme: dark;
    --page:        #0b1020;
    --surface:     #141b2d;
    --panel:       #1b2338;
    --brand:       #8fb4ff;
    --accent:      #38bdf8;
    --text-primary:#f0efec;
    --text-secondary:#c3c2b7;
    --muted:       #898781;
    --grid:        #2c3346;
    --axis:        #383835;
    --border:      rgba(255,255,255,0.12);
    --series-1:    #3987e5;
    --series-2:    #d95926;
    --pos:         #3987e5;
    --neg:         #e66767;
    --neutral:     #383835;
  }}
  * {{ box-sizing:border-box; }}
  body {{ margin:0; background:var(--page); color:var(--text-primary);
    font-family: system-ui,-apple-system,"Segoe UI",sans-serif; font-size:14px; line-height:1.5; }}
  .wrap {{ max-width:1180px; margin:0 auto; padding:28px 20px 60px; }}
  header {{ background:var(--brand); color:#fff; border-radius:12px; padding:22px 26px; margin-bottom:20px; }}
  header h1 {{ margin:0 0 6px; font-size:22px; letter-spacing:.2px; }}
  header p {{ margin:0; opacity:.85; font-size:13px; }}
  header .tbtn {{ float:right; background:rgba(255,255,255,.14); color:#fff; border:1px solid rgba(255,255,255,.3);
    border-radius:7px; padding:6px 12px; cursor:pointer; font-size:12px; }}
  .card {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:20px 22px; margin-bottom:18px; }}
  .card > h2 {{ margin:0 0 4px; font-size:16px; }}
  .card > .sub {{ margin:0 0 16px; color:var(--text-secondary); font-size:13px; }}
  .hero {{ display:flex; gap:28px; align-items:center; flex-wrap:wrap; }}
  .hero-n {{ font-size:60px; font-weight:650; line-height:1; letter-spacing:-1px; }}
  .hero-t {{ max-width:620px; }}
  .hero-t .lead {{ font-size:15px; color:var(--text-secondary); }}
  .tiles {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(158px,1fr)); gap:12px; margin-top:18px; }}
  .tile {{ background:var(--surface); border:1px solid var(--border); border-radius:10px; padding:13px 15px; }}
  .t-label {{ font-size:11px; letter-spacing:.5px; text-transform:uppercase; color:var(--muted); }}
  .t-value {{ font-size:27px; font-weight:640; margin:3px 0 1px; }}
  .t-sub {{ font-size:11.5px; color:var(--text-secondary); }}
  .v-critical {{ color:var(--critical); }}
  .v-warning {{ color:var(--serious); }}
  .v-good {{ color:var(--good); }}
  .legend {{ display:flex; gap:18px; flex-wrap:wrap; margin:2px 0 10px; font-size:12.5px; color:var(--text-secondary); }}
  .lg {{ display:inline-flex; align-items:center; gap:7px; }}
  .sw {{ width:11px; height:11px; border-radius:3px; display:inline-block; }}
  .sw.pos {{ background:var(--pos); }} .sw.neg {{ background:var(--neg); }}
  .sw.s-pdf {{ background:var(--series-1); }} .sw.s-odoo {{ background:var(--series-2); }}
  .chart {{ width:100%; height:auto; display:block; overflow:visible; }}
  .grid {{ stroke:var(--grid); stroke-width:1; }}
  .axis {{ stroke:var(--axis); stroke-width:1; }}
  .tick {{ fill:var(--muted); font-size:11px; }}
  .blabel {{ fill:var(--text-secondary); font-size:12px; font-variant-numeric:tabular-nums; }}
  .bval {{ fill:var(--text-primary); font-size:11.5px; font-variant-numeric:tabular-nums; }}
  .bin {{ fill:#ffffff; font-size:11.5px; font-weight:600; font-variant-numeric:tabular-nums; }}
  .bar-pos {{ fill:var(--pos); }} .bar-neg {{ fill:var(--neg); }}
  .bar-s-pdf {{ fill:var(--series-1); }} .bar-s-odoo {{ fill:var(--series-2); }}
  .bar {{ cursor:default; }}
  .bar:hover rect {{ opacity:.82; }}
  table {{ width:100%; border-collapse:collapse; font-size:12.5px; }}
  th {{ text-align:left; font-size:11px; letter-spacing:.4px; text-transform:uppercase; color:var(--muted);
    border-bottom:1px solid var(--border); padding:7px 8px; white-space:nowrap; }}
  td {{ padding:7px 8px; border-bottom:1px solid var(--grid); vertical-align:top; }}
  td.n {{ text-align:right; font-variant-numeric:tabular-nums; white-space:nowrap; }}
  td.u {{ font-weight:640; font-variant-numeric:tabular-nums; }}
  td.note {{ color:var(--text-secondary); font-size:11.5px; max-width:210px; overflow-wrap:anywhere; }}
  td.ct {{ font-size:11px; color:var(--text-secondary); white-space:nowrap; }}
  tr:hover td {{ background:var(--surface); }}
  .badge {{ display:inline-block; padding:2px 8px; border-radius:20px; font-size:11px; white-space:nowrap;
    border:1px solid; }}
  .badge-good {{ color:var(--good); border-color:var(--good); }}
  .badge-warning {{ color:var(--text-primary); border-color:var(--warning); background:rgba(250,178,25,.14); }}
  .badge-serious {{ color:var(--text-primary); border-color:var(--serious); background:rgba(236,131,90,.16); }}
  .badge-critical {{ color:var(--critical); border-color:var(--critical); }}
  .notes li {{ margin-bottom:7px; }}
  .notes {{ font-size:13px; color:var(--text-secondary); }}
  #tip {{ position:fixed; pointer-events:none; background:var(--brand); color:#fff; padding:6px 10px;
    border-radius:7px; font-size:12px; opacity:0; transition:opacity .1s; z-index:50; max-width:320px; }}
  @media (prefers-color-scheme: dark) {{
    :root:where(:not([data-theme="light"])) #tip {{ background:#2b3a63; }}
  }}
  :root[data-theme="dark"] #tip {{ background:#2b3a63; }}
  footer {{ color:var(--muted); font-size:11.5px; margin-top:26px; }}
  .scroll {{ overflow-x:auto; }}
</style></head>
<body>
<div class="wrap">
<header>
  <button class="tbtn" id="themeBtn" type="button">Light / dark</button>
  <h1>Park Residency &mdash; PDF inventory vs Odoo 19</h1>
  <p>Source: <code>PR Inventory - Original Do NOT Use (3).pdf</code> (footer date 10/26/2026) &nbsp;&middot;&nbsp;
     Odoo database <code>sgc_mt_parkgroup</code>, project <code>property.project</code> #139 &mdash; {len(raw)} units on each side</p>
</header>

<div class="card">
  <div class="hero">
    <div class="hero-n v-critical">{len(status_mm)}</div>
    <div class="hero-t">
      <div style="font-size:16px;font-weight:620;margin-bottom:3px">units where sold status disagrees</div>
      <div class="lead">Both files cover the same {len(raw)} units, so every difference is a data conflict, not a scope gap.
      Across the list price the Odoo book is <b>AED {aed(gap)}</b> above the PDF; {len(big_price)} of the
      {len(price_diffs)} price differences are material (&gt; AED 1), the rest are rounding.</div>
    </div>
  </div>
  <div class="tiles">
    {tile("Units matched", f"{len(raw)}/{len(raw)}", "PDF rows vs Odoo property.details")}
    {tile("Sold status conflicts", str(len(status_mm)), "units: " + ", ".join(r["unit"] for r in status_mm), "v-critical")}
    {tile("List-price differences", str(len(price_diffs)), f"{len(big_price)} material &middot; AED {aed(total_abs_price_diff, 0)} gross", "v-warning")}
    {tile("Sold-price differences", str(len(sold_price_diffs)), "on units the PDF marks SOLD", "v-warning")}
    {tile("Sold, no contract", str(len(no_contract)), "units: " + ", ".join(r["unit"] for r in no_contract), "v-warning")}
    {tile("Area / type differences", f"{len(area_mm)} / {len(type_mm)}", "0.01 sq ft tolerance; type mapped")}
  </div>
</div>

<div class="card">
  <h2>List-price difference per unit</h2>
  <p class="sub">PDF <i>Amount</i> minus Odoo <i>price</i>, AED. Only units that differ by more than AED 0.01 are shown.
     {len(price_diffs)} units; gross absolute difference AED {aed(total_abs_price_diff)}.</p>
  <div class="legend">{legend_a}</div>
  {''.join(a)}
</div>

<div class="card">
  <h2>Units sold per floor</h2>
  <p class="sub">PDF counts units whose status is SOLD; Odoo counts units in state <i>sold</i> or <i>booked</i>.
     PDF {pdf_sold} sold / {pdf_avail} available &nbsp;&middot;&nbsp; Odoo {odoo_sold} sold + {odoo_booked} booked / {odoo_avail} available.</p>
  <div class="legend">{legend_b}</div>
  {''.join(B)}
</div>

<div class="card">
  <h2>Every unit that differs</h2>
  <p class="sub">{len(flagged)} units carry at least one flag. Sold-price columns are blank where the source file has no value. Unit type matched on every unit ({len(type_mm)} differences), so it is not shown here.</p>
  <div class="scroll"><table>
    <thead><tr>
      <th>Unit</th><th>PDF amount</th><th>Odoo price</th><th>Diff</th>
      <th>PDF status</th><th>Odoo state</th><th>PDF sold price</th><th>Odoo sale price</th><th>Sold diff</th>
      <th>Contract</th><th>Flag</th><th>PDF note</th>
    </tr></thead>
    <tbody>{''.join(trs)}</tbody>
  </table></div>
</div>

<div class="card">
  <h2>Value reconciliation</h2>
  <p class="sub">Where both sides carry a value for the same unit.</p>
  <div class="scroll"><table>
    <thead><tr><th>Measure</th><th>PDF</th><th>Odoo</th><th>Difference</th></tr></thead>
    <tbody>
      <tr><td>Sum of list price, all {len(raw)} units</td><td class="n">{aed(pdf_amt)}</td><td class="n">{aed(odoo_price)}</td><td class="n">{aed(odoo_price - pdf_amt)}</td></tr>
      <tr><td>Sold price, {len(matched_sold)} units the PDF marks SOLD and prices</td><td class="n">{aed(pdf_sold_sum)}</td><td class="n">{aed(odoo_sold_sum)}</td><td class="n">{aed(odoo_sold_sum - pdf_sold_sum)}</td></tr>
      <tr><td>PDF footer total (its Sold Price column, {len(footer_rows)} rows)</td><td class="n">{aed(pdf_footer_total)}</td><td class="n">{aed(odoo_footer_total)}</td><td class="n">{aed(odoo_footer_total - pdf_footer_total)}</td></tr>
      <tr><td>Units marked sold</td><td class="n">{pdf_sold}</td><td class="n">{odoo_sold + odoo_booked}</td><td class="n">{odoo_sold + odoo_booked - pdf_sold}</td></tr>
      <tr><td>Units marked available</td><td class="n">{pdf_avail}</td><td class="n">{odoo_avail}</td><td class="n">{odoo_avail - pdf_avail}</td></tr>
    </tbody>
  </table></div>
</div>

<div class="card notes">
  <h2>How to read this &mdash; and what the source file says</h2>
  <ul>
    <li>The PDF's own footer total, <b>AED {aed(pdf_footer_total)}</b>, is the sum of its <i>Sold Price</i> column
        ({len(footer_rows)} rows), not the sum of its <i>Amount</i> column (AED {aed(pdf_amt)}). It also sweeps in
        unit {", ".join(avail_priced)}, which the PDF lists as <i>Available</i> but still prices &mdash; so the PDF total
        counts an unsold unit as sold value.</li>
    <li>The PDF marks {pdf_sold} units SOLD but leaves the <i>Sold Price</i> cell blank on {len(sold_no_price)} of them:
        {", ".join(sold_no_price)}. Any total drawn from that column is therefore incomplete on its face.</li>
    <li>The PDF is stamped <i>DISCLAIMER: UNIT AVAILABILITY VARIES ON TIME OF BOOKING</i> and the file name carries
        &ldquo;Original Do NOT Use&rdquo;. Treat the PDF as the statement of record only after the conflicts below are closed.</li>
    <li>{len(no_contract)} units are flagged sold in Odoo with no sale contract attached:
        {", ".join(r["unit"] for r in no_contract)}.</li>
    {f'<li>Unit 213 carries two contracts in Odoo - one <i>spa_signed</i> and one <i>cancelled</i> - and the PDF marks it SOLD with the note "Pending for KYC and Booking report".</li>' if multi else ''}
    {f'<li>Unit 217 is marked SOLD in both, and the PDF asks for the booking report to be checked; a signed contract exists in Odoo.</li>' if any(r["unit"] == "217" for r in comp) else ''}
    <li>Amount differences are exact to the cent unless flagged as rounding. Area is compared at 0.01 sq ft;
        Odoo stores area rounded to 2 decimals while the PDF carries 6.</li>
  </ul>
</div>

<footer>
  Generated {__import__("datetime").date.today().isoformat()} &middot; Odoo 19 / database <code>sgc_mt_parkgroup</code> &middot;
  source tables <code>property_details</code>, <code>sale_contract</code> &middot;
  raw SQL transcripts in <code>../evidence/</code>, rebuild with <code>scripts/compare_inventory.py</code> and
  <code>scripts/make_dashboard.py</code>.
</footer>
</div>
<div id="tip"></div>
<script>
(function () {{
  var tip = document.getElementById('tip');
  document.querySelectorAll('.bar').forEach(function (g) {{
    g.addEventListener('mousemove', function (e) {{
      tip.innerHTML = g.getAttribute('data-tip').split(' | ').join('<br>');
      tip.style.opacity = 1;
      var x = e.clientX + 14, y = e.clientY + 16;
      var r = tip.getBoundingClientRect();
      if (x + r.width > innerWidth - 8) x = e.clientX - r.width - 14;
      if (y + r.height > innerHeight - 8) y = e.clientY - r.height - 14;
      tip.style.left = x + 'px'; tip.style.top = y + 'px';
    }});
    g.addEventListener('mouseleave', function () {{ tip.style.opacity = 0; }});
  }});
  var btn = document.getElementById('themeBtn');
  btn.addEventListener('click', function () {{
    var cur = document.documentElement.getAttribute('data-theme');
    if (!cur) cur = matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
    document.documentElement.setAttribute('data-theme', cur === 'dark' ? 'light' : 'dark');
  }});
}})();
</script>
</body></html>
"""
    (OUT / "05_dashboard.html").write_text(doc, encoding="utf-8")
    print("wrote", OUT / "05_dashboard.html", len(doc), "bytes")
    print("flagged units:", len(flagged))


if __name__ == "__main__":
    build()
