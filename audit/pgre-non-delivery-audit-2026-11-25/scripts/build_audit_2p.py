"""Final audit report: 2 pages, lifecycle-sequenced, findings + proof + user impact."""
from __future__ import annotations
import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer,
                                Table, TableStyle, PageBreak)

BASE = r"C:\Parkgroup Data\audit\pgre-non-delivery-audit-2026-11-25"
OUT = os.path.join(BASE, "deliverables", "PGRE_Audit_Report_2026-11-25.pdf")
AUD = "2026-11-25"

NAVY = colors.HexColor("#1F2A44"); STEEL = colors.HexColor("#2E5A88")
LIGHT = colors.HexColor("#EEF2F7"); GREY = colors.HexColor("#D3D9E3")
RED = colors.HexColor("#A93226"); DARKRED = colors.HexColor("#7B241C"); AMBER = colors.HexColor("#B9770E")

ss = getSampleStyleSheet()
TITLE = ParagraphStyle("T", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=12.5, textColor=NAVY, leading=15, spaceAfter=0)
SUB = ParagraphStyle("S", parent=ss["BodyText"], fontName="Helvetica", fontSize=7.0, textColor=colors.HexColor("#333333"), leading=8.6)
CELL = ParagraphStyle("C", parent=ss["BodyText"], fontName="Helvetica", fontSize=6.5, leading=7.8, alignment=TA_LEFT, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold")
CELLC = ParagraphStyle("CC", parent=CELL, alignment=TA_CENTER)
HDR = ParagraphStyle("H", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, fontSize=6.7)
NOTE = ParagraphStyle("N", parent=CELL, fontSize=6.5, leading=8.2, textColor=colors.HexColor("#333333"))

def P(t, s=CELL): return Paragraph(t, s)

def on_page(canv, doc):
    canv.saveState(); w, h = A4
    canv.setFillColor(NAVY); canv.rect(0, h-11.5*mm, w, 11.5*mm, fill=1, stroke=0)
    canv.setFillColor(colors.white); canv.setFont("Helvetica-Bold", 7.1)
    canv.drawString(12*mm, h-7.3*mm, "Odoo Implementation Audit — Multi-Company Real Estate Developer")
    canv.drawRightString(w-12*mm, h-7.3*mm, "CONFIDENTIAL — For the Group CFO")
    canv.setFont("Helvetica", 6.4); canv.setFillColor(colors.HexColor("#D6DCE8"))
    canv.drawString(12*mm, h-9.9*mm, "pgre.odoo.com · 7 companies · 717 units · audited 2026-11-25 · read-only, account level (uid 77)")
    canv.setStrokeColor(GREY); canv.setLineWidth(0.5); canv.line(12*mm, 10*mm, w-12*mm, 10*mm)
    canv.setFillColor(colors.HexColor("#555555")); canv.setFont("Helvetica", 6.2)
    canv.drawString(12*mm, 6.3*mm, "NOT DELIVERED = nothing built · FAILED = built but broken · PARTIAL = partly usable · BLOCKED = not readable · OUT OF SCOPE = client responsibility")
    canv.drawRightString(w-12*mm, 6.3*mm, f"Page {doc.page} of 2")
    canv.restoreState()

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=12*mm, rightMargin=12*mm, topMargin=14*mm, bottomMargin=11*mm,
                      title="Odoo Implementation Audit — Real Estate Developer — 2026-11-25", author="Parkgroup — Group CFO Office")
doc.addPageTemplates([PageTemplate(id="m", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=on_page)])

def table(rows, heads, widths):
    data = [[P(h, HDR) for h in heads]]
    for r in rows:
        data.append([P(r[0], CELLB), P(r[1], CELLB), P(r[2], CELLC), P(r[3]), P(r[4]), P(AUD, CELLC)])
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("BACKGROUND",(0,0),(-1,0),NAVY),("GRID",(0,0),(-1,-1),0.4,GREY),
          ("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,LIGHT]),
          ("TOPPADDING",(0,0),(-1,-1),1.6),("BOTTOMPADDING",(0,0),(-1,-1),1.6),
          ("LEFTPADDING",(0,0),(-1,-1),2.2),("RIGHTPADDING",(0,0),(-1,-1),2.2)]
    for i, r in enumerate(rows, start=1):
        s = r[2]
        c = RED if s.startswith("NOT DELIVERED") else (DARKRED if s.startswith("FAILED") else
            (AMBER if s.startswith("PARTIAL") else STEEL))
        st.append(("TEXTCOLOR",(2,i),(2,i),c))
    t.setStyle(TableStyle(st))
    return t

# ---------- PAGE 1: lifecycle order ----------
P1 = [
 ("L-01","Group and company set-up","PARTIAL",
  "7 companies. AIWA VAT disabled. Park Homes registered to United States. Lock dates empty on 7/7. 3 of 305 customers have a TRN.",
  "Finance cannot produce one group position; VAT treatment differs company to company and cannot be relied on."),
 ("L-02","Unit inventory master","PARTIAL",
  "717 units as product records, all priced per SFT, 0 with a unit type, 15 with bedrooms, 142 marked sellable. 983 products in total.",
  "Sales cannot filter by unit type or bedroom; availability cannot be trusted; every unit is priced on the wrong basis."),
 ("L-03","Lead capture and qualification","FAILED",
  "431 leads: New 203, SPA 223, Oqood 0. Lead source blank on 431/431. 0 activities logged.",
  "Marketing cannot see which channel produces buyers; every lead appears unsourced."),
 ("L-04","Pipeline and ownership control","FAILED",
  "431/431 won-status pending, 0 lost. 5 leads with no user, 10 with no partner, 1 team for 15 users; 108 of 431 owned by one user.",
  "Managers cannot tell what is stuck, stalled or dead; most leads have no accountable owner."),
 ("L-05","KYC, AML and buyer due diligence","NOT DELIVERED",
  "kyc.application ABSENT. aml.screening.result ABSENT. 302 of 305 customers have no TRN.",
  "Compliance cannot evidence screening; buyers are invoiced without verified identity or tax status."),
 ("L-06","EOI, reservation and booking","NOT DELIVERED",
  "No EOI or booking model. 1 sale.order and 7 order lines in the entire tenant.",
  "No record of who reserved which unit; double-selling cannot be prevented."),
 ("L-07","SPA and contract fee schedule","NOT DELIVERED",
  "sale.contract.fee ABSENT. No SPA record, agreed price trail or per-unit fee schedule.",
  "Contract fees are re-keyed by hand; there is no evidence of what was agreed with the buyer."),
 ("L-08","Payment plan configuration","FAILED",
  "55,277 instalments. 49,575 without invoice, 55,202 without buyer. 'Installment 68' due 3030-01-12 for AED 10,563.95, no buyer.",
  "Plans cannot be enforced or explained to buyers; instalments exist with no contract behind them."),
 ("L-09","Instalment invoicing and billing dates","FAILED",
  "16,397 moves. 261 invoices dated after baseline, out to 2029–2031 and 3030. 5,853 duplicate invoice references.",
  "Buyers receive invoices late or for the wrong period; duplicates cause disputes and double-payment risk."),
 ("L-10","Receivables and collections","FAILED",
  "1,269 unpaid invoices, AED 36,797,623.13 outstanding, up AED 209,708.59 in 16 days. 0 payments fully reconciled.",
  "Collection is reactive; ageing is unreliable; cash position is reported late."),
 ("L-11","Escrow for off-plan sales","NOT DELIVERED",
  "escrow.allocation ABSENT. No escrow account, allocation or release control.",
  "No evidence of escrow allocation or release; direct regulatory exposure on off-plan sales."),
 ("L-12","Broker and commission management","NOT DELIVERED",
  "property.commission.line ABSENT. sgc.broker.application ABSENT. Commission recorded as free text.",
  "Broker commission is calculated manually; disputes and leakage cannot be traced."),
 ("L-13","Handover and snagging","NOT DELIVERED",
  "handover.checklist ABSENT. No handover record, milestone or snag list.",
  "Keys, snags and handover dates are untracked; buyer handover cannot be evidenced."),
 ("L-14","Compliance cases and audit trail","NOT DELIVERED",
  "sgc.sales.compliance.case and sgc.compliance.case ABSENT. No lock dates on any company. 1,183 cancellations without approval trail.",
  "No case file or approval evidence; cancellations and reversals cannot be explained to auditors."),
 ("L-15","Group reporting and consolidation","FAILED",
  "1,570 accounts (540 expense), 220 journals, 14 analytic accounts for 7 companies. No locked period.",
  "No reliable unit, project or company P&L; month-end figures can still change after reporting."),
]
W1 = [8*mm, 25*mm, 15*mm, 65*mm, 58*mm, 15*mm]

S = []
S.append(Spacer(1, 1*mm))
S.append(P("Part 1 — Delivery Against the Real Estate Lifecycle", TITLE))
S.append(Spacer(1, 0.8*mm))
S.append(P("In process order, from company set-up to consolidation. 0 of 15 capabilities operate end-to-end on 2026-11-25.", SUB))
S.append(Spacer(1, 1.8*mm))
S.append(table(P1, ["#", "Lifecycle stage", "Status", "Finding and proof (live 2026-11-25)", "User-facing challenge", "Audited"], W1))
S.append(Spacer(1, 1.4*mm))
S.append(P("Pattern: the records exist (717 units, 55,277 instalments, 431 leads) but the linkage, controls and automation that make them operable do not. "
           "Where something was built it is misconfigured; where it was not built the gap is total. Staff work around the system, which produces the data quality problems above.", NOTE))
S.append(PageBreak())

# ---------- PAGE 2: system and data ----------
P2 = [
 ("F-01","Chart of accounts and journals","FAILED",
  "1,570 accounts, 540 of them expense. 220 journals: 80 bank, 35 cash, 90 general, 7 purchase, 7 sale, 1 credit. Journal code BNK1 reused across companies.",
  "Postings land in the wrong accounts; every report by nature or company needs manual correction."),
 ("F-02","Period lock and close","FAILED",
  "Lock date empty on all 7 companies. 2 draft moves remain. 1,183 cancelled invoices with no approval or reversal trail.",
  "Any user can post into a reported month; closing the books is not enforceable."),
 ("F-03","Reference and duplicate control","FAILED",
  "5,853 invoices share duplicate references. Invoice numbering restarts by year on top of the duplicates.",
  "Auditors cannot tie invoices to contracts; duplicate payment risk is real."),
 ("F-04","Credit note and refund logic","FAILED",
  "1,183 cancelled invoices against 1 outbound refund and 0 inbound refunds. Cancellation is used where credit notes are required.",
  "Revenue reversals are invisible; credit control and buyer statements are wrong."),
 ("F-05","Tax configuration","FAILED",
  "37 taxes at 0% and 126 at 5%. 302 of 305 customers have no TRN. AIWA company VAT disabled.",
  "VAT returns and buyer tax invoices are wrong at source."),
 ("F-06","Company master data","FAILED",
  "Park Homes International Real Estate LLC registered to United States (country 233).",
  "Wrong country drives wrong tax, currency and legal document behaviour."),
 ("F-07","Payment terms and fee lines","FAILED",
  "56 payment terms, all free text: 'PRY 206 PAYMENT PLAN', 'PGV 302', '302 5% DP', '209', '50%DO'. 686 free-text fee lines. RAK Fee AED 76,990.44 and 108,579.44.",
  "Billing staff re-key every schedule; the same plan is entered differently by different users."),
 ("F-08","CRM ownership and source","FAILED",
  "5 leads with no user, 10 with no partner, 1 team for 15 users. One user owns 108 of 431 leads. Lead source empty on all 431.",
  "Leads sit unassigned; no SLA, no conversion measurement, no accountability."),
 ("F-09","Analytic and cost structure","PARTIAL",
  "14 analytic accounts across 7 companies. Not mapped to projects, units or cost centres.",
  "No unit or project profitability; cost allocation is manual."),
 ("F-10","Billing date integrity","FAILED",
  "261 invoices dated after baseline, extending to 2027, 2030, 2031 and 3030. Example: INV/2031/00002 dated 2031-08-15 for AED 5,792.66.",
  "Revenue and receivables are stated in the wrong periods; forecasts cannot be trusted."),
 ("F-11","Data entry quality","FAILED",
  "Leads named '213', '5%', 'R01 Penthouse', '302 5% DP'. Payment terms and fees entered as prose rather than structured data.",
  "Reporting on this data requires manual cleaning every time; errors are not detectable by the system."),
 ("X-01","Reconciliation","OUT OF SCOPE",
  "0 payments fully reconciled, 8,026 partial reconciliations, 4 bank statements with 1 line. Client finance responsibility.",
  "Listed for completeness only; not counted as consultant failure."),
 ("X-02","Admin-only objects","BLOCKED",
  "mail.mail, ir.cron and base.automation return Access denied for uid 77. Mail queue, cron and automation not assessed.",
  "Mail delivery and scheduled jobs cannot be verified with the access provided."),
]
W2 = [8*mm, 26*mm, 15*mm, 77*mm, 45*mm, 15*mm]

S.append(Spacer(1, 1*mm))
S.append(P("Part 2 — System and Data Findings Behind the Lifecycle Failures", TITLE))
S.append(Spacer(1, 0.8*mm))
S.append(P("Ordered from master data to controls. Every figure is a live read; no record was created, modified or deleted.", SUB))
S.append(Spacer(1, 1.8*mm))
S.append(table(P2, ["#", "Area", "Status", "Finding and proof (live 2026-11-25)", "User-facing challenge", "Audited"], W2))
S.append(Spacer(1, 1.5*mm))
S.append(P("Professional assessment", ParagraphStyle("PA", parent=NOTE, fontName="Helvetica-Bold", fontSize=7.2, textColor=NAVY, spaceAfter=1)))
S.append(P("The tenant is a partial accounting ledger, not a delivered real-estate platform. Of 15 lifecycle capabilities, 6 were not delivered at all, 7 were built but fail in operation, and 2 are partial; none operates end-to-end. "
           "The failure is consistent: where records exist the controls and linkage are missing, and where controls were attempted the configuration is wrong. "
           "This is non-delivery against the engaged scope; the user-facing challenges above are its direct operational consequence.", NOTE))
S.append(Spacer(1, 1*mm))
S.append(P("Evidence: evidence/live_probe_2026-11-25.json (27 metrics) · evidence/proof_2026-11-25.json (row-level samples) · baseline audit/pgre-requirements-2026-11-09 (27 gaps, 937 h).", NOTE))

doc.build(S)
print("PDF:", OUT, os.path.getsize(OUT), "bytes")