"""Final: one-page real-estate implementation delivery status (multi-company developer)."""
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
OUT = os.path.join(BASE, "deliverables", "PGRE_RealEstate_Implementation_Status_2026-11-25.pdf")
AUD = "2026-11-25"

NAVY = colors.HexColor("#1F2A44"); STEEL = colors.HexColor("#2E5A88")
LIGHT = colors.HexColor("#EEF2F7"); GREY = colors.HexColor("#D9DEE7")
RED = colors.HexColor("#A93226"); DARKRED = colors.HexColor("#7B241C"); AMBER = colors.HexColor("#B9770E")

ss = getSampleStyleSheet()
TITLE = ParagraphStyle("T", parent=ss["Title"], fontName="Helvetica-Bold", fontSize=13.5, textColor=NAVY, leading=16, spaceAfter=0)
SUB = ParagraphStyle("S", parent=ss["BodyText"], fontName="Helvetica", fontSize=7.4, textColor=STEEL, alignment=TA_CENTER, leading=9)
CELL = ParagraphStyle("C", parent=ss["BodyText"], fontName="Helvetica", fontSize=6.7, leading=8.1, alignment=TA_LEFT, spaceAfter=0)
CELLB = ParagraphStyle("CB", parent=CELL, fontName="Helvetica-Bold")
CELLC = ParagraphStyle("CC", parent=CELL, alignment=TA_CENTER)
HDR = ParagraphStyle("H", parent=CELL, fontName="Helvetica-Bold", textColor=colors.white, fontSize=6.9)

def P(t, s=CELL): return Paragraph(t, s)

def on_page(canv, doc):
    canv.saveState(); w, h = A4
    canv.setFillColor(NAVY); canv.rect(0, h-12*mm, w, 12*mm, fill=1, stroke=0)
    canv.setFillColor(colors.white); canv.setFont("Helvetica-Bold", 7.2)
    canv.drawString(12*mm, h-7.6*mm, "Odoo Implementation Delivery — Multi-Company Real Estate Developer")
    canv.drawRightString(w-12*mm, h-7.6*mm, "CONFIDENTIAL — For the Group CFO")
    canv.setFont("Helvetica", 6.6); canv.setFillColor(colors.HexColor("#D6DCE8"))
    canv.drawString(12*mm, h-10.2*mm, "pgre.odoo.com · 7 companies · end-to-end real estate lifecycle · read-only account-level audit")
    canv.setStrokeColor(GREY); canv.setLineWidth(0.5); canv.line(12*mm, 10.5*mm, w-12*mm, 10.5*mm)
    canv.setFillColor(colors.HexColor("#555555")); canv.setFont("Helvetica", 6.4)
    canv.drawString(12*mm, 6.6*mm, "Status: NOT DELIVERED = nothing built · FAILED = built but broken · PARTIAL = partly usable · figures read live on the audited date; no record changed.")
    canv.drawRightString(w-12*mm, 6.6*mm, f"Page {doc.page}")
    canv.restoreState()

doc = BaseDocTemplate(OUT, pagesize=A4, leftMargin=12*mm, rightMargin=12*mm, topMargin=15*mm, bottomMargin=12*mm,
                      title="Odoo Implementation Delivery Status — Real Estate Developer — 2026-11-25",
                      author="Parkgroup — Group CFO Office")
doc.addPageTemplates([PageTemplate(id="m", frames=[Frame(doc.leftMargin, doc.bottomMargin, doc.width, doc.height, id="f")], onPage=on_page)])

# (ref, capability required to run a multi-company RE developer, status, proof live 2026-11-25)
R = [
 ("R-01","Group multi-company operating model and intercompany (7 companies)","PARTIAL",
  "7 companies live; AIWA VAT off; Park Homes registered United States; period locks empty 7/7; 302/305 customers no TRN"),
 ("R-02","End-to-end sales spine: lead → EOI → booking → SPA → won","FAILED",
  "431 leads: New 203, SPA 223, Oqood 0; 0 activities; 431/431 won-status pending; 0 lost; 1 sale.order"),
 ("R-03","Payment plan → automated invoicing for every instalment","FAILED",
  "55,277 instalments; 49,575 with no invoice; 55,202 with no buyer; bills dated to 2031 and 3030"),
 ("R-04","Receivables, billing dates and collection control","FAILED",
  "AED 36,797,623 unpaid (up AED 209,709 in 16 days); 261 future-dated invoices; 5,853 duplicate refs"),
 ("R-05","Escrow management for off-plan sales (allocation, release)","NOT DELIVERED",
  "escrow.allocation model ABSENT; no escrow accounts; no release control"),
 ("R-06","Broker and commission management (internal + external)","NOT DELIVERED",
  "property.commission.line ABSENT; sgc.broker.application ABSENT; commission tracked as free text"),
 ("R-07","Handover, snagging and unit handover checklist","NOT DELIVERED",
  "handover.checklist ABSENT; no handover record or milestone in the system"),
 ("R-08","KYC / AML screening and buyer due diligence","NOT DELIVERED",
  "kyc.application ABSENT; aml.screening.result ABSENT; 3 of 305 customers carry a TRN"),
 ("R-09","Fee engine (SPA, DLD, admin, RAK fees) per unit","FAILED",
  "686 free-text fee lines; 56 ad-hoc payment terms ('213','5%','40/60'); RAK Fee AED 76,990/108,579"),
 ("R-10","Credit notes, refunds and cancellation control","FAILED",
  "1,183 cancelled invoices (was 720); out_refund 1, in_refund 0; no approval trail"),
 ("R-11","Compliance case management and audit trail","NOT DELIVERED",
  "sgc.sales.compliance.case / sgc.compliance.case ABSENT; no lock dates on any company"),
 ("R-12","Integration and exception handling with group systems","NOT DELIVERED",
  "sgc.pgre.sync ABSENT; sync.exception ABSENT; no interface or retry queue"),
 ("R-13","Customer communication log (WhatsApp / documents)","NOT DELIVERED",
  "sgc.wa_log ABSENT; no outbound log; mail queue not visible at account level"),
 ("R-14","Training and adoption so staff operate the system","NOT DELIVERED",
  "0 CRM activities; 431/431 leads without activity deadline; leads typed as '213','5%','R01 Penthouse'"),
]

data = [[P("#",HDR), P("Capability a multi-company real-estate developer must run on Odoo",HDR),
         P("Status",HDR), P("Proof of failure / partial delivery (live 2026-11-25)",HDR), P("Audited",HDR)]]
for ref, cap, st, proof in R:
    data.append([P(ref,CELLB), P(cap,CELLB), P(st,CELLC), P(proof), P(AUD,CELLC)])

widths = [9*mm, 47*mm, 18*mm, 83*mm, 15*mm]  # 172mm frame (12mm margins)
t = Table(data, colWidths=widths, repeatRows=1)
st = [("BACKGROUND",(0,0),(-1,0),NAVY),("GRID",(0,0),(-1,-1),0.4,GREY),
      ("VALIGN",(0,0),(-1,-1),"TOP"),("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,LIGHT]),
      ("TOPPADDING",(0,0),(-1,-1),1.7),("BOTTOMPADDING",(0,0),(-1,-1),1.7),
      ("LEFTPADDING",(0,0),(-1,-1),2.5),("RIGHTPADDING",(0,0),(-1,-1),2.5)]
for i,(ref,cap,status,proof) in enumerate(R, start=1):
    c = RED if status=="NOT DELIVERED" else (DARKRED if status=="FAILED" else AMBER)
    st.append(("TEXTCOLOR",(2,i),(2,i),c))
t.setStyle(TableStyle(st))

S = []
S.append(Spacer(1, 2*mm))
S.append(P("Odoo Implementation Delivery Status — Real Estate Developer Group", TITLE))
S.append(Spacer(1, 1.2*mm))
S.append(P("What the consultants were engaged to deliver so Parkgroup can operate as a multi-company real-estate developer "
           "end-to-end — ranked by importance. 0 of 14 capabilities delivered end-to-end.", SUB))
S.append(Spacer(1, 2.2*mm))
S.append(t)
S.append(Spacer(1, 1.6*mm))
S.append(P("Result: the core real-estate chain is not operable. Sales does not flow from lead to SPA, payment plans do not invoice, "
           "escrow / commission / handover / KYC do not exist, and the 7-company group has no working intercompany or lock controls. "
           "A system in this state cannot run a developer business; it records fragments of one. Evidence: evidence/live_probe_2026-11-25.json, "
           "evidence/proof_2026-11-25.json. Reconciliation is client scope and is excluded.", CELL))

doc.build(S)
print("PDF:", OUT, os.path.getsize(OUT), "bytes")