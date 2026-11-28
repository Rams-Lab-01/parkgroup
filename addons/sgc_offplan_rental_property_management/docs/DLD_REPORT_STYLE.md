# DLD / RERA report design system

The property-management reports are rendered with the official Dubai Land
Department / RERA paper-form identity. This document is the reference for the
shared layout in `report/property_report_common.xml`.

## Official reference forms

Source templates: `/root/forms` (RERA Form A/B, Ejari unified tenancy contract,
lease brokerage agreement, Seller & Buyer agreement, Form I).

## Design tokens (measured from the official PDFs)

| Token | Value | Use |
|---|---|---|
| DLD green | `#37983F` | section bands, table heads, footer vision, KPI accents |
| Light green | `#ABCAA2` | secondary / badge borders |
| Ejari navy | `#252C50` | tenancy (Ejari) section bands |
| Label fill | `#EDEDEE` | field label cells, zebra rows |
| Stripe | `#F7F7F7` | alternate value rows |
| Grid | `#C3C8CD` | 1 px table grid |
| Ink | `#1A1A1A` | body text |
| Muted | `#555B60` | subtitles, meta |
| Header rule | `#1F2A33` | rule under the logo band |

## Layout

* A4 portrait, margins 27 mm top / 16 mm bottom / 14 mm sides.
* **Header** (repeated on every page by wkhtmltopdf):
  * RERA family: Government of Dubai (red calligraphy) left; RERA + Dubai Land
    Department lockup right; 1.6 px rule below.
  * Ejari family: Government of Dubai (emblem + wordmark) left; DLD lockup right.
* **Title**: Arabic line over the English title, centred, then the
  contract-number strip (English left / Arabic right).
* **Section bands**: solid green (or navy), white bold English left, Arabic
  right.
* **Fields**: 1 px grid, grey label cell, striped value cells.
* **Footer** (repeated on every page): green DLD vision line, 
  `www.dubailand.gov.ae`, Arabic vision, company · report · page.

## Themes

The root document element carries the theme class:

```xml
<div class="o_pmg_doc article o_pmg_theme_rera"> ... </div>   <!-- default, green -->
<div class="o_pmg_doc article o_pmg_theme_ejari"> ... </div>  <!-- Ejari navy -->
<div class="o_pmg_doc article o_pmg_theme_dld"> ... </div>    <!-- DLD light green -->
```

Set `<t t-set="report_theme">ejari</t>` before calling the letterhead so the
header logo variant matches the theme. The tenancy contract
(`rent_contract_report_template`) uses `ejari`; the broker–tenant lease
brokerage agreement (`lease_brokerage_tenant_template`) uses `dld` (light-green
bands, Gov. emblem + RERA + DLD header); every other report uses the default
green RERA theme.

## Bilingual titles

Each template sets the English title and (optionally) the Arabic line:

```xml
<t t-set="report_title">Tenancy Contract</t>
<t t-set="report_title_ar">عقد إيجار موحد</t>
```

Section banners use:

```xml
<div class="o_pmg_section-heading">
    <span class="o_pmg_h-en">Parties</span>
    <span class="o_pmg_h-ar" dir="rtl">الأطراف</span>
</div>
```

## Assets

* `static/img/dld/gov_dubai_red.png` – Government of Dubai (red), RERA forms
* `static/img/dld/gov_dubai.png` – Government of Dubai emblem + wordmark, Ejari forms
* `static/img/dld/rera.png` – RERA logo
* `static/img/dld/dld_full.png` – Dubai Land Department lockup
* `static/img/dld/dld_seal.png` – DLD palm seal
* `static/fonts/NotoNaskhArabic-*.ttf` – Arabic text (embedded as data URIs)
* `static/fonts/NS-*.ttf` – Noto Sans Latin (embedded as data URIs)

Fonts and logos are inlined by `models/core/res_company_report.py`
(`_pmg_font_css()` / `_pmg_logo()`), because wkhtmltopdf cannot fetch a font by
URL and the print container has no Arabic font installed.

## Adding a new report

1. Call `property_report_styles`, `property_report_letterhead`,
   `property_report_title`, and `property_report_footer` like the existing
   reports.
2. Use `o_pmg_section` / `o_pmg_section-heading` / `o_pmg_section-body` for
   sections and `o_pmg_dl` or `o_pmg_table` for data.
3. Add the Arabic section labels and title.

> Official logos are used on these forms for DLD/RERA submission and
> broker-authored contract documents. Do not reuse them for unrelated
> marketing material without DLD authorisation.
