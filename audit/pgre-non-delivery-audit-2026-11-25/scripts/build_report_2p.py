"""Final 2-page audit: findings only, terse, real-estate delivery + system/data defects."""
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
GREEN = colors.HexColor("#1E8449")

ss = getSampleStyleSheet()
TITLE = ParagraphStyle("T", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=14, textColor=NAVY, leading=17, spaceAfter=0)
PART = ParagraphStyle("P", parent=ss["BodyText"], fontName="Helvetica-Bold", fontSize=8.4, textColor=STEEL, leading=10)
SUB = ParagraphStyle("S", parent=ss["BodyText"], fontName="Helvetica", fontSize=7.2, textColor=colors.HexColor("#333333"), alignment=TA_CENTER, leading=8.8)
CELL = ParagraphStyle("C", parent=ss["BodyText"], fontName="Helvetica", fontSize=7.0, leading=8.5, alignment=TA_LEFT, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold")
CELLC = ParagraphStyle("CC", parent=CELL, alignment=TA_CENTER)
HDR = ParagraphStyle("H", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, fontSize=7.1)
FOOT = ParagraphStyle("F", parent=CELL, fontSize=6.6, leading=8.0, textColor=colors.HexColor("#333333"))

def P(t, s=CELL): return Paragraph(t, s)

def on_page(canv, doc):
    canv.saveState(); w, h = A4
    canv.setFillColor(NAVY); canv.rect(0, h-12*mm, w, 12*mm, fill=1, stroke=0)
    canv.setFillColor(colors.white); canv.setFont("Helvetica-Bold", 7.2)
    canv.drawString(12*mm, h-7.6*mm, "Odoo Implementation Audit — Multi-Company Real Estate Developer")
    canv.drawRightString(w-12*mm, h-7.6*mm, "CONFIDENTIAL — For the Group CFO")
    canv.setFont("Helvetica", 6.5); canv.setFillColor(colors.HexColor("#D6DCE8"))
    canv.drawString(12*mm, h-10.2*mm, "pgre.odoo.com (pgre-main-23539443) · 7 companies · audited 2026-11-25 · read-only, account level (uid 77)")
    canv.setStrokeColor(GREY); canv.setLineWidth(0.5); canv.line(12*mm, 10.5*mm, w-12*mm, 10.5*mm)
    canv.setFillColor(colors.HexColor("#555555")); canv.setFont("Helvetica", 6.3)
    canv.drawString(12*mm, 6.6*mm, "NOT DELIVERED = nothing built · FAILED = built but broken · PARTIAL = partly usable · BLOCKED = not readable with this key · OUT OF SCOPE = client responsibility")
    canv.drawRightString(w-12*mm, 6.6*mm, f"Page {doc.page} of 2")
    canv.restoreState()

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=12*mm, rightMargin=12*mm, topMargin=14.5*mm, bottomMargin=11.5*mm,
                      title="Odoo Implementation Audit — Real Estate Developer — 2026-11-25", author="Parkgroup — Group CFO Office")
doc.addPageTemplates([PageTemplate(id="m", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=on_page)])

def build_table(rows, heads, widths, status_col=2):
    data = [[P(h, HDR) for h in heads]]
    for r in rows:
        data.append([P(r[0], CELLB), P(r[1], CELLB), P(r[2], CELLC), P(r[3]), P(r[4]), P(AUD, CELLC)])
    t = Table(data, colWidths=widths, repeatRows=1)
    st = [("BACKGROUND",(0,0),(-1,0),NAVY),("GRID",(0,0),(-1,-1),0.4,GREY),
          ("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,LIGHT]),
          ("TOPPADDING",(0,0),(-1,-1),1.8),("BOTTOMPADDING",(0,0),(-1,-1),1.8),
          ("LEFTPADDING",(0,0),(-1,-1),2.4),("RIGHTPADDING",(0,0),(-1,-1),2.4)]
    for i, r in enumerate(rows, start=1):
        s = r[status_col]
        c = RED if s.startswith("NOT DELIVERED") else (DARKRED if s.startswith("FAILED") else
            (AMBER if s.startswith("PARTIAL") else (GREEN if s.startswith("DELIVERED") else STEEL)))
        st.append(("TEXTCOLOR",(status_col,i),(status_col,i),c))
    t.setStyle(TableStyle(st))
    return t

# ---------------- PAGE 1: real-estate delivery ----------------
P1 = [
 ("R-01","Group model: 7 companies, intercompany, consolidation","PARTIAL",
  "7 companies live. AIWA VAT disabled. Park Homes registered to United States. Lock dates empty on 7/7. 302 of 305 customers have no TRN. No intercompany or consolidation delivery evidenced.","—"),
 ("R-02","CRM pipeline: lead → qualified → proposition → won","FAILED",
  "431 leads: New 203, SPA 223, Oqood 0. 0 activities, 431/431 won-status pending, 0 lost. Lead source blank on 431/431. One team, 15 users.","—"),
 ("R-03","EOI, reservation and booking","NOT DELIVERED",
  "No EOI or booking model. 1 sale.order in total. No reservation, hold or release record.","—"),
 ("R-04","Sales contract / SPA and contract fees","NOT DELIVERED",
  "sale.contract.fee ABSENT. No SPA record, no fee schedule per unit, no contract state control.","—"),
 ("R-05","Payment plan and instalment invoicing","FAILED",
  "55,277 instalments. 49,575 have no invoice. 55,202 have no buyer. Due dates run to 2031 and 3030.","—"),
 ("R-06","Receivables and billing-date control","FAILED",
  "AED 36,797,623 unpaid, up AED 209,709 in 16 days. 261 invoices future-dated. 5,853 duplicate invoice references.","—"),
 ("R-07","Escrow for off-plan sales","NOT DELIVERED",
  "escrow.allocation ABSENT. No escrow account, no allocation, no release control.","—"),
 ("R-08","Broker and commission management","NOT DELIVERED",
  "property.commission.line ABSENT. sgc.broker.application ABSENT. Commission recorded as free text only.","—"),
 ("R-09","Handover and snagging","NOT DELIVERED",
  "handover.checklist ABSENT. No handover record, milestone or snag list.","—"),
 ("R-10","KYC / AML and buyer due diligence","NOT DELIVERED",
  "kyc.application ABSENT. aml.screening.result ABSENT. 3 of 305 customers carry a TRN.","—"),
 ("R-11","Fee engine: SPA, DLD, admin, RAK fees","FAILED",
  "686 free-text fee lines. 56 ad-hoc payment terms: '213', '5%', '40/60', 'R01 Penthouse'. RAK Fee AED 76,990.44 and 108,579.44.","—"),
 ("R-12","Credit notes, refunds, cancellations","FAILED",
  "1,183 cancelled invoices (was 720). out_refund 1, in_refund 0. No approval trail.","—"),
 ("R-13","Compliance cases and audit trail","NOT DELIVERED",
  "sgc.sales.compliance.case and sgc.compliance.case ABSENT. No lock dates on any company.","—"),
 ("R-14","Group-system integration and exceptions","NOT DELIVERED",
  "sgc.pgre.sync ABSENT. sync.exception ABSENT. No interface, retry queue or exception handling.","—"),
 ("R-15","Customer communication log","NOT DELIVERED",
  "sgc.wa_log ABSENT. No WhatsApp, document or outbound log.","—"),
 ("R-16","Training and adoption","NOT DELIVERED",
  "0 CRM activities. 431/431 leads without activity deadline. Leads typed as '213', '5%', 'R01 Penthouse'.","—"),
]
W1 = [9*mm, 45*mm, 17*mm, 96*mm, 15*mm]

S = []
S.append(Spacer(1, 1.5*mm))
S.append(P("Part 1 — End-to-End Real Estate Delivery", TITLE))
S.append(Spacer(1, 1*mm))
S.append(P("Required to operate a multi-company developer, ranked by importance. 0 of 16 delivered end-to-end.", SUB))
S.append(Spacer(1, 2*mm))
S.append(build_table([(r[0], r[1], r[2], r[3]) for r in P1],
                     ["#", "Capability required", "Status", "Finding and proof (live 2026-11-25)", "Audited"],
                     W1))
S.append(Spacer(1, 1.6*mm))
S.append(P("Verdict: the real-estate chain is not operable. Sales do not flow from lead to SPA, payment plans do not invoice, "
           "and escrow, commission, handover, KYC and compliance do not exist. The group has no working intercompany, lock or consolidation control.", FOOT))
S.append(PageBreak())

# ---------------- PAGE 2: system and data findings ----------------
P2 = [
 ("F-01","Chart and journals","FAILED",
  "1,570 accounts, of which 540 expense. 220 journals: 80 bank, 35 cash, 90 general, 7 purchase, 7 sale, 1 credit. Journal code BNK1 reused across companies."),
 ("F-02","Period and close control","FAILED",
  "Lock date empty on all 7 companies. 2 draft moves remain. 1,183 cancellations with no approval and no reversal trail."),
 ("F-03","Reference integrity","FAILED",
  "5,853 invoices share duplicate references. Invoice naming restarts per year (INV/2030, INV/2031) on top of the duplicates."),
 ("F-04","Refund and credit logic","FAILED",
  "1,183 cancelled invoices against 1 outbound refund and 0 inbound refunds. Cancellation used where credit notes are required."),
 ("F-05","Instalment master","FAILED",
  "55,277 loan.line records. 49,575 without invoice. 55,202 without partner. Example: 'Installment 68', due 3030-01-12, AED 10,563.95, no buyer."),
 ("F-06","Tax configuration","FAILED",
  "37 taxes at 0% and 126 at 5%. 302 of 305 customers have no TRN. AIWA company VAT disabled."),
 ("F-07","Company master data","FAILED",
  "Park Homes International Real Estate LLC registered to United States (country 233). Group billing and VAT treatment therefore wrong."),
 ("F-08","Payment terms and fees","FAILED",
  "56 payment terms, all free text: 'PRY 206 PAYMENT PLAN', 'PGV 302', '302 5% DP', '209', '50%DO'. 686 free-text fee lines. No structured schedule."),
 ("F-09","CRM ownership","FAILED",
  "5 leads with no user, 10 with no partner, 1 team for 15 users. One user owns 108 of 431 leads. Lead source empty on all 431."),
 ("F-10","Analytic structure","PARTIAL",
  "14 analytic accounts across 7 companies. Not mapped to projects, units or cost centres."),
 ("F-11","Billing dates","FAILED",
  "261 invoices dated after the baseline, extending to 2027, 2030, 2031 and 3030. Revenue and receivables periods therefore misstated."),
 ("X-01","Reconciliation","OUT OF SCOPE",
  "0 payments fully reconciled, 8,026 partial reconciliations, 1 bank statement line. Client finance responsibility, recorded for completeness only."),
 ("X-02","Admin-only objects","BLOCKED",
  "mail.mail, ir.cron and base.automation return Access denied for uid 77. Mail queue, cron and automation behaviour not assessed."),
]
W2 = [9*mm, 30*mm, 19*mm, 109*mm, 15*mm]

S.append(Spacer(1, 1.5*mm))
S.append(P("Part 2 — System, Accounting and Data Findings", TITLE))
S.append(Spacer(1, 1*mm))
S.append(P("Defects found in what was built. Every figure is a live read on 2026-11-25; no record was created, modified or deleted.", SUB))
S.append(Spacer(1, 2*mm))
S.append(build_table([(r[0], r[1], r[2], r[3]) for r in P2],
                     ["#", "Area", "Status", "Finding and proof (live 2026-11-25)", "Audited"],
                     W2))
S.append(Spacer(1, 1.6*mm))
S.append(P("Evidence: evidence/live_probe_2026-11-25.json (27 metrics) and evidence/proof_2026-11-25.json (row-level samples). "
           "Baseline: audit/pgre-requirements-2026-11-09 (27 gaps, 937 h). Retainer start date and fee are commercial terms from the services agreement; not technical evidence.", FOOT))
S.append(Spacer(1, 1.2*mm))
S.append(P("Overall: 11 of 13 system areas failed, 1 partial, 0 fully delivered. Access-blocked and client-scope items are marked, not counted as consultant failure.", FOOT))

doc.build(S)
print("PDF:", OUT, os.path.getsize(OUT), "bytes")