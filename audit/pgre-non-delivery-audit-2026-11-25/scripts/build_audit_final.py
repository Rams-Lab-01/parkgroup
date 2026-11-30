"""Final 2-page audit report. ASCII-only. Corrected for the partial real-estate suite."""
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
FS = 8.2
LEAD = 10.2
PAD = 3.3

NAVY = colors.HexColor("#1B2A41"); STEEL = colors.HexColor("#2E5A88")
BAND = colors.HexColor("#F3F6FA"); LINE = colors.HexColor("#C9D2DE")
RED = colors.HexColor("#A93226"); DARKRED = colors.HexColor("#7B241C"); AMBER = colors.HexColor("#B9770E")
MUTED = colors.HexColor("#5A6675")

ss = getSampleStyleSheet()
TITLE = ParagraphStyle("T", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=14.5, textColor=NAVY, leading=17, spaceAfter=0)
SUB = ParagraphStyle("S", parent=ss["BodyText"], fontName="Helvetica", fontSize=8.3, textColor=MUTED, leading=10.5)
CELL = ParagraphStyle("C", parent=ss["BodyText"], fontName="Helvetica", fontSize=FS, leading=LEAD, alignment=TA_LEFT, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold", textColor=colors.HexColor("#1B2A41"))
CELLC = ParagraphStyle("CC", parent=CELL, alignment=TA_CENTER)
HDR = ParagraphStyle("H", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, fontSize=FS-0.25, leading=LEAD-0.4)
NOTE = ParagraphStyle("N", parent=CELL, fontSize=FS-0.1, leading=LEAD+0.3, textColor=colors.HexColor("#2B3442"))
KPI_N = ParagraphStyle("KN", parent=CELL, fontName="Helvetica-Bold", fontSize=15, leading=16, alignment=TA_CENTER)
KPI_L = ParagraphStyle("KL", parent=CELL, fontSize=6.4, leading=7.4, alignment=TA_CENTER, textColor=MUTED)

def P(t, s=CELL): return Paragraph(t, s)

def on_page(canv, doc):
    canv.saveState(); w, h = A4
    canv.setFillColor(NAVY); canv.rect(0, h-13.5*mm, w, 13.5*mm, fill=1, stroke=0)
    canv.setFillColor(colors.white); canv.setFont("Helvetica-Bold", 8.2)
    canv.drawString(12*mm, h-8.1*mm, "Odoo Implementation Audit - Multi-Company Real Estate Developer")
    canv.drawRightString(w-12*mm, h-8.1*mm, "CONFIDENTIAL - For the Group CFO")
    canv.setFont("Helvetica", 7.1); canv.setFillColor(colors.HexColor("#C7D0DF"))
    canv.drawString(12*mm, h-11.2*mm, "pgre.odoo.com  |  7 companies  |  717 units  |  audited 2026-11-25  |  read-only, account level (uid 77)")
    canv.setStrokeColor(LINE); canv.setLineWidth(0.6); canv.line(12*mm, 10.5*mm, w-12*mm, 10.5*mm)
    canv.setFillColor(colors.HexColor("#5F6B7A")); canv.setFont("Helvetica", 6.8)
    canv.drawString(12*mm, 6.6*mm, "NOT DELIVERED = nothing built  |  FAILED = built but broken  |  PARTIAL = built, partly usable  |  BLOCKED = not readable  |  OUT OF SCOPE = client responsibility")
    canv.drawRightString(w-12*mm, 6.6*mm, f"Page {doc.page} of 2")
    canv.restoreState()

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=12*mm, rightMargin=12*mm, topMargin=15*mm, bottomMargin=12*mm,
                      title="Odoo Implementation Audit - Real Estate Developer - 2026-11-25", author="Parkgroup - Group CFO Office")
doc.addPageTemplates([PageTemplate(id="m", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=on_page)])

def kpi_strip(items):
    big = [Paragraph(n, ParagraphStyle("k", parent=KPI_N, textColor=col)) for n, label, col in items]
    small = [Paragraph(label, KPI_L) for n, label, col in items]
    inner = Table([big, small], colWidths=[doc.width/len(items)]*len(items))
    inner.setStyle(TableStyle([("ALIGN",(0,0),(-1,-1),"CENTER"),("VALIGN",(0,0),(-1,-1),"MIDDLE"),
                               ("TOPPADDING",(0,0),(-1,0),5),("BOTTOMPADDING",(0,1),(-1,1),5),
                               ("BACKGROUND",(0,0),(-1,-1),BAND),("BOX",(0,0),(-1,-1),0.6,LINE),
                               ("INNERGRID",(0,0),(-1,-1),0.6,colors.white)]))
    return inner

def table(rows, heads, widths):
    data = [[P(h, HDR) for h in heads]]
    for r in rows:
        data.append([P(r[0], CELLB), P(r[1], CELLB), P(r[2], CELLC), P(r[3]), P(r[4]), P(AUD, CELLC)])
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("BACKGROUND",(0,0),(-1,0),NAVY),("GRID",(0,0),(-1,-1),0.45,LINE),
          ("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,BAND]),
          ("TOPPADDING",(0,0),(-1,-1),PAD),("BOTTOMPADDING",(0,0),(-1,-1),PAD),
          ("LEFTPADDING",(0,0),(-1,-1),3.0),("RIGHTPADDING",(0,0),(-1,-1),3.0),
          ("TOPPADDING",(0,0),(-1,0),PAD+0.4),("BOTTOMPADDING",(0,0),(-1,0),PAD+0.4)]
    for i, r in enumerate(rows, start=1):
        s = r[2]
        c = RED if s.startswith("NOT DELIVERED") else (DARKRED if s.startswith("FAILED") else
            (AMBER if s.startswith("PARTIAL") else STEEL))
        st.append(("TEXTCOLOR",(2,i),(2,i),c))
    t.setStyle(TableStyle(st))
    return t

P1 = [
 ("L-01","Group and company set-up","PARTIAL",
  "7 companies. AIWA VAT off. Park Homes country = United States. Lock dates empty 7/7. 3/305 customers have a TRN.",
  "Finance cannot produce one group position; VAT treatment differs by company and cannot be relied on."),
 ("L-02","Unit inventory master","PARTIAL",
  "717 units, all priced per SFT, 0 with a unit type, 15 with bedrooms, 142 sellable. Property type master: 1 record.",
  "Sales cannot filter by unit type or bedroom; availability and pricing basis cannot be trusted."),
 ("L-03","Lead capture, pipeline and ownership","FAILED",
  "431 leads: New 203, SPA 223, Oqood 0; 431/431 won-status pending; 0 lost; 0 activities; source blank 431/431. 5 no user, 10 no partner; 108/431 one user.",
  "No channel attribution, no owner, no SLA; managers cannot see what is stalled."),
 ("L-04","KYC, AML and buyer due diligence","NOT DELIVERED",
  "kyc.application and aml.screening.result ABSENT. 302/305 customers have no TRN.",
  "Compliance cannot evidence screening; buyers are invoiced without verified identity or tax status."),
 ("L-05","EOI, booking and reservation","PARTIAL",
  "property.reservation, EOI/booking form and reports exist. 354 records: 226 confirmed, 122 canceled, 6 draft. 0 contracted; 3 created in 30 days; eoi.payment.wizard unused.",
  "Bookings exist but stall: 34% cancelled, none reaches contracted, intake is 3 in 30 days."),
 ("L-06","SPA and contract workflow","PARTIAL",
  "309 contracts, all linked to a reservation: 231 confirmed, 76 cancelled, 2 draft. SPA approval: 4/4 pending, 0 completed. 1 contract in 30 days.",
  "Contracts are signed but SPA approval never closes; reservation status is never set to contracted (238 confirmed reservations hold a contract)."),
 ("L-07","Payment plan configuration","FAILED",
  "55,277 instalments; 49,575 without invoice; 55,202 without buyer. 'Installment 68' due 3030-01-12, AED 10,563.95, no buyer.",
  "Plans cannot be enforced or explained to buyers; instalments exist with no contract behind them."),
 ("L-08","Instalment invoicing and billing dates","FAILED",
  "16,397 moves; 5,729 property-tagged invoices. 261 future-dated to 2029-2031/3030; 5,853 duplicate refs; 49,575 instalments never invoiced.",
  "Buyers receive invoices late or for the wrong period; duplicates cause disputes and double-payment risk."),
 ("L-09","Receivables and collections","FAILED",
  "1,269 unpaid invoices; AED 36,797,623.13 outstanding, +AED 209,708.59 in 16 days; 0 payments reconciled.",
  "Collection is reactive; ageing is unreliable; cash position is reported late."),
 ("L-10","Escrow for off-plan sales","NOT DELIVERED",
  "escrow.allocation ABSENT. No escrow account, allocation or release control.",
  "No evidence of escrow allocation or release; direct regulatory exposure on off-plan sales."),
 ("L-11","Fee and charges engine","PARTIAL",
  "3,504 property charge configs; 1,066 reservation charge lines, AED 2,139,397.67. Still 686 free-text fee lines and 56 ad-hoc terms.",
  "Charges work where configured, but staff still key fees and plans by hand, so amounts differ per user."),
 ("L-12","Broker and commission management","PARTIAL",
  "158 broker registrations: 77 contact created, 81 under review, 0 approved. sales.commission lines: 0, though 354 reservations carry % commission.",
  "Brokers are onboarded but never approved; commission is never recorded, so payouts are manual."),
 ("L-13","Handover and snagging","NOT DELIVERED",
  "handover.checklist ABSENT. No handover record, milestone or snag list.",
  "Keys, snags and handover dates are untracked; buyer handover cannot be evidenced."),
 ("L-14","Compliance cases and audit trail","FAILED",
  "SPA approval 4/4 pending, 0 completed. Compliance case models ABSENT. No lock dates 7/7. 1,183 cancellations without approval trail.",
  "No approval is ever completed or evidenced; cancellations cannot be explained to auditors."),
 ("L-15","Group reporting and consolidation","FAILED",
  "1,570 accounts (540 expense), 220 journals, 14 analytic accounts for 7 companies. No locked period.",
  "No reliable unit, project or company P&L; month-end figures can still change after reporting."),
]
W1 = [10*mm, 25*mm, 16*mm, 66*mm, 54*mm, 15*mm]

S = []
S.append(Spacer(1, 1*mm))
S.append(P("Part 1 - Delivery Against the Real Estate Lifecycle", TITLE))
S.append(Spacer(1, 1.2*mm))
S.append(P("In process order, from company set-up to consolidation. 0 of 15 capabilities operate end-to-end on 2026-11-25.", SUB))
S.append(Spacer(1, 2.2*mm))
S.append(kpi_strip([("3","NOT DELIVERED",RED),("6","FAILED",DARKRED),("6","PARTIAL",AMBER),("0","END-TO-END",NAVY)]))
S.append(Spacer(1, 2.4*mm))
S.append(table(P1, ["#", "Lifecycle stage", "Status", "Finding and proof (live 2026-11-25)", "User-facing challenge", "Audited"], W1))
S.append(Spacer(1, 2.0*mm))
S.append(P("Partially built and used (354 reservations, 309 contracts, 5,729 property-tagged invoices, AED 2.14M charges) but stalled: no reservation reaches contracted, SPA approvals never complete, commission never records, and intake is 3 reservations / 1 contract in 30 days.", NOTE))
S.append(PageBreak())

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
W2 = [10*mm, 27*mm, 16*mm, 76*mm, 42*mm, 15*mm]

S.append(Spacer(1, 1*mm))
S.append(P("Part 2 - System and Data Findings Behind the Lifecycle Failures", TITLE))
S.append(Spacer(1, 1.2*mm))
S.append(P("Ordered from master data to controls. Every figure is a live read; no record was created, modified or deleted.", SUB))
S.append(Spacer(1, 2.2*mm))
S.append(kpi_strip([("10","FAILED",DARKRED),("1","PARTIAL",AMBER),("2","CAVEATS",STEEL),("0","CLEAN",NAVY)]))
S.append(Spacer(1, 2.4*mm))
S.append(table(P2, ["#", "Area", "Status", "Finding and proof (live 2026-11-25)", "User-facing challenge", "Audited"], W2))
S.append(Spacer(1, 2.2*mm))
S.append(P("Professional assessment", ParagraphStyle("PA", parent=NOTE, fontName="Helvetica-Bold", fontSize=8.4, textColor=NAVY, spaceAfter=1.5)))
S.append(P("The tenant holds a real-estate suite that was built and used, but it is stalled and disconnected. Reservations, contracts and SPA approval exist; no reservation reaches contracted, no SPA approval completes, no commission is recorded, and broker registrations are never approved. "
           "The accounting layer underneath is misconfigured or uncontrolled: wrong country, disabled VAT, no lock dates, duplicate references and 1,183 cancellations without reversal. "
           "The result is a partial platform that cannot run a multi-company developer end-to-end.", NOTE))
S.append(Spacer(1, 1.4*mm))
S.append(P("Evidence: evidence/live_probe_2026-11-25.json (27 metrics)  |  evidence/proof_2026-11-25.json (row-level samples)  |  baseline audit/pgre-requirements-2026-11-09 (27 gaps, 937 h).", NOTE))
S.append(Spacer(1, 1.2*mm))
S.append(P("Scope: pgre.odoo.com only. parkgroup.sgctech.ai and the Odoo 19 VPS tenant are out of scope; reconciliation is client responsibility. Read-only audit: no record was created, modified or deleted.", NOTE))

doc.build(S)
print("PDF:", OUT, os.path.getsize(OUT), "bytes")