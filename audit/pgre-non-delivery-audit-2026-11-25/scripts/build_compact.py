"""Compact single-table non-delivery report (Finding | Proof | Audited date)."""
from __future__ import annotations
import os
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT, TA_CENTER
from reportlab.platypus import (BaseDocTemplate, PageTemplate, Frame, Paragraph, Spacer,
                                Table, TableStyle)

BASE = r"C:\Parkgroup Data\audit\pgre-non-delivery-audit-2026-11-25"
OUT = os.path.join(BASE, "deliverables", "PGRE_NonDelivery_Compact_2026-11-25.pdf")
AUD = "2026-11-25"

NAVY = colors.HexColor("#1F2A44"); STEEL = colors.HexColor("#2E5A88")
LIGHT = colors.HexColor("#EEF2F7"); GREY = colors.HexColor("#D9DEE7")
RED = colors.HexColor("#B03A2E"); AMBER = colors.HexColor("#B9770E"); GREEN = colors.HexColor("#1E8449")

ss = getSampleStyleSheet()
TITLE = ParagraphStyle("T", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=15, textColor=NAVY, leading=18)
SUB = ParagraphStyle("S", parent=ss["BodyText"], fontName="Helvetica", fontSize=8, textColor=STEEL, alignment=TA_CENTER, leading=10)
SUB2 = ParagraphStyle("S2", parent=ss["BodyText"], fontName="Helvetica", fontSize=8, textColor=colors.HexColor("#2A4A70"), alignment=TA_CENTER, leading=10)
CELL = ParagraphStyle("C", parent=ss["BodyText"], fontName="Helvetica", fontSize=6.9, leading=8.4, alignment=TA_LEFT, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold")
CELLC = ParagraphStyle("CC", parent=CELL, alignment=TA_CENTER)
HDR = ParagraphStyle("H", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, fontSize=7.2)

def P(t, s=CELL): return Paragraph(t, s)

def on_page(canv, doc):
    canv.saveState(); w, h = A4
    canv.setFillColor(NAVY); canv.rect(0, h-11*mm, w, 11*mm, fill=1, stroke=0)
    canv.setFillColor(colors.white); canv.setFont("Helvetica-Bold", 7.2)
    canv.drawString(14*mm, h-7.5*mm, "PGRE (pgre.odoo.com) — Consultant Non-Delivery — Compact Findings")
    canv.drawRightString(w-14*mm, h-7.5*mm, "CONFIDENTIAL — Prepared for the Group CFO")
    canv.drawString(14*mm, h-9.4*mm, "Claude Code subscription — 15 seats · 12 consumers · AED 0 (fully subscribed, no SaaS charge)")
    canv.setStrokeColor(GREY); canv.setLineWidth(0.5); canv.line(14*mm, 11*mm, w-14*mm, 11*mm)
    canv.setFillColor(colors.HexColor("#555555")); canv.setFont("Helvetica", 6.8)
    canv.drawString(14*mm, 7*mm, "Read-only audit · pgre.odoo.com only · reconciliation excluded (client scope) · account-level access (uid 77)")
    canv.drawRightString(w-14*mm, 7*mm, f"Page {doc.page}")
    canv.restoreState()

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=14*mm, rightMargin=14*mm, topMargin=15*mm, bottomMargin=13*mm,
                      title="PGRE Non-Delivery — Compact Findings 2026-11-25", author="Parkgroup — GCFO Office")
doc.addPageTemplates([PageTemplate(id="m", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=on_page)])

# rows: (ref, area, finding, proof, verdict)
R = [
 ("F-01","Functionality","0 of 26 in-scope requirements delivered; system not remediated","27-gap scope baselined 2026-11-09; 0 met at audit","FAIL"),
 ("F-02","Functionality","All 12 remediation models absent (escrow, commission, sync, KYC, broker, fee, handover, compliance)","ir.model check: 12/12 ABSENT","FAIL"),
 ("F-03","Functionality","Schedule unenforceable: most instalments have no invoice and no buyer","loan.line 55,277; no-invoice 49,575; no-partner 55,202 (99.9%)","FAIL"),
 ("F-04","Functionality","Receivables not managed; billing dates into 2029–2031","Unpaid AED 36,797,623 (was 36.59M); 261 future-dated invoices","FAIL"),
 ("F-05","Functionality","Wrong reversal logic: cancelling instead of credit notes; duplicates rising","Cancelled 1,183 (was 720); refunds out 1 / in 0; duplicated-ref 5,853","FAIL"),
 ("F-06","Functionality","No fee engine: fees are free text; ad-hoc payment plans","686 free-text fee lines; 56 payment terms (e.g. '213','5%','40/60')","FAIL"),
 ("F-07","Functionality","No period lock / close control; chart & journal sprawl","Locks empty 7/7; 220 journals; 1,570 accounts (540 expense)","FAIL"),
 ("F-08","Functionality","VAT/TRN wrong; one company mis-registered to US","3/305 customers have TRN; Park Homes country = United States","FAIL"),
 ("F-09","Functionality","No KYC, commission, escrow or handover controls exist","Models absent; sale.order = 1; 14 analytic accounts only","FAIL"),
 ("C-01","Functionality","CRM pipeline empty in the middle; nothing closes","431 leads; New 203; SPA 223; Oqood 0; 431 pending; 0 lost","FAIL"),
 ("C-02","Functionality","No lead ownership / accountability","5 leads no owner; 10 no partner; 1 team; Cristine 108/431","FAIL"),
 ("T-01","Training","No effective training or adoption","0 CRM activities; 431/431 leads no activity deadline","FAIL"),
 ("T-02","Training","Untrained data entry; single point of failure","Leads named '213','5%','R01 Penthouse'; departed employee active; no 2FA","FAIL"),
 ("T-03","Timeliness","~12 months of monthly retainer, no proper service; no go-live","0/26 delivered; no UAT certificate; no go-live handover","FAIL"),
 ("T-04","Timeliness","Regressed in the last 16 days, not improved","AR +AED 209,708; cancellations +463; future-dated +25; dup +78","FAIL"),
 ("X-01","Caveat","Reconciliation is client scope — excluded (not a consultant failure)","Bank rec 1 statement line; is_reconciled flag only","OUT OF SCOPE"),
 ("X-02","Caveat","Access-blocked areas not assessed (account-level key)","mail.mail / ir.cron / base.automation: Access denied","BLOCKED"),
 ("CC-01","Commercial","Claude Code subscription — fully subscribed, no SaaS charge","15 seats · 12 consumers · AED 0","OK"),
]

data = [[P("#",HDR), P("Area",HDR), P("Finding",HDR), P("Proof (live, 2026-11-25)",HDR), P("Audited",HDR), P("Verdict",HDR)]]
for ref, area, find, proof, verd in R:
    data.append([P(ref,CELLB), P(area), P(find), P(proof), P(AUD,CELLC), P(verd,CELLB)])

widths = [9*mm, 17*mm, 50*mm, 61*mm, 15*mm, 30*mm]  # = 182mm
t = Table(data, colWidths=widths, repeatRows=1)
st = [("BACKGROUND",(0,0),(-1,0),NAVY),("GRID",(0,0),(-1,-1),0.4,GREY),
      ("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,LIGHT]),
      ("TOPPADDING",(0,0),(-1,-1),2),("BOTTOMPADDING",(0,0),(-1,-1),2),
      ("LEFTPADDING",(0,0),(-1,-1),3),("RIGHTPADDING",(0,0),(-1,-1),3)]
for i,(ref,area,find,proof,verd) in enumerate(R, start=1):
    col = RED if verd=="FAIL" else (colors.grey if verd=="OUT OF SCOPE" else STEEL)
    st.append(("TEXTCOLOR",(5,i),(5,i),col))
t.setStyle(TableStyle(st))

S = []
S.append(Spacer(1, 3*mm))
S.append(P("Implementation Non-Delivery — Compact Findings", TITLE))
S.append(Spacer(1, 1.5*mm))
S.append(P("pgre.odoo.com (DB pgre-main-23539443) · Claude Code subscription — 15 seats · 12 consumers · AED 0 · monthly retainer ~12 months · account-level read (uid 77) · baseline 2026-11-09 · reconciliation excluded (client scope)", SUB2))
S.append(Spacer(1, 3*mm))
S.append(t)
S.append(Spacer(1, 2*mm))
S.append(P("Verdict: FAIL = obligation not met · OUT OF SCOPE = client responsibility · BLOCKED = not readable with this key. "
           "All figures are a read-only live reading on the audited date; no record was created, modified or deleted. "
           "Full evidence: evidence/live_probe_2026-11-25.json, evidence/proof_2026-11-25.json.", CELL))

doc.build(S)
print("compact PDF:", OUT, os.path.getsize(OUT), "bytes")