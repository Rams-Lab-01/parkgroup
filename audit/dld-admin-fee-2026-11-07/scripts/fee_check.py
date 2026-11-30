# Odoo shell on a mail-dead CLONE after upgrading sgc_offplan_rental_property_management to 19.0.2.134.
# Checks the migration result, then runs the fee flow on real contracts and ROLLS BACK. Exit code != 0 on failure.
import sys
from datetime import timedelta
from odoo import fields
from odoo.exceptions import UserError

Contract, Fee, Move = env['sale.contract'], env['sale.contract.fee'], env['account.move']
today = fields.Date.context_today(Fee)
ok = True


def check(cond, msg):
    global ok
    print(('PASS ' if cond else 'FAIL ') + msg)
    ok = ok and bool(cond)


def n_invoices():
    return Move.search_count([('move_type', '=', 'out_invoice')])


# 1. Migration: existing (PGRE) contracts never raise fees; their fee invoices are listed, once each, on the buyer's contract.
check(not Contract.search_count([('fee_auto', '=', True)]), 'all existing contracts have fee_auto off')
linked = Fee.search([('invoice_id', '!=', False)])
check(len(linked) == len(linked.invoice_id), 'no fee invoice listed twice (%s lines)' % len(linked))
check(all(Contract._sgc_is_fee_move(f.invoice_id) for f in linked), 'every listed invoice is a fee by its reference')
check(all(f.invoice_id.sold_id == f.contract_id or f.invoice_id.partner_id.commercial_partner_id == f.contract_id.buyer_id.commercial_partner_id
          for f in linked), 'every listed invoice belongs to that contract or its buyer')
print('   listed by kind:', {k: len(linked.filtered(lambda f: f.fee_kind == k)) for k in ('dld', 'oqood', 'admin', 'registration', 'rak')})
before = n_invoices()
Fee._cron_fee_invoices()
check(n_invoices() == before, 'cron raises no invoice while every contract is PGRE-sourced')
check(Fee.search_count([]) == len(linked), 'cron re-listing adds no line')
pgre_line = linked[:1]
try:
    pgre_line.copy({'invoice_id': False, 'due_date': today}).action_generate_invoice()
    check(False, 'manual Invoice on a PGRE contract is refused')
except UserError:
    check(True, 'manual Invoice on a PGRE contract is refused')

# 2. Standard plan: fees wait for the booking, then are invoiced at once, due booking-paid + 30 days (not before today).
project = env['property.project'].search([('name', '=', 'Park Residency')], limit=1)
project.fee_rule_ids = [(5, 0, 0)] + [(0, 0, v) for v in (
    {'sequence': 1, 'fee_kind': 'dld', 'amount_type': 'percent', 'value': 4.0, 'timing': 'after_booking'},
    {'sequence': 2, 'fee_kind': 'oqood', 'amount_type': 'fixed', 'value': 1050.0, 'timing': 'after_booking'},
    {'sequence': 3, 'fee_kind': 'admin', 'amount_type': 'fixed', 'value': 3500.0, 'timing': 'after_booking'},
    {'sequence': 4, 'fee_kind': 'rak', 'amount_type': 'percent', 'value': 4.0, 'timing': 'handover'})]


def picks(paid, n):
    out = Contract.browse()
    for c in Contract.search([('property_id.project_id', '=', project.id), ('state', 'not in', ('cancelled', 'refunded')), ('buyer_id', '!=', False)]):
        first = c.installment_ids.filtered(lambda l: l.state != 'cancelled').sorted(lambda l: (l.sequence, l.due_date or today))[:1]
        if first.invoice_id.state == 'posted' and (first.invoice_id.payment_state in ('paid', 'in_payment')) == paid:
            out |= c
        if len(out) == n:
            break
    return out


std, refunded = picks(True, 2)
unpaid = picks(False, 1)
check(std and refunded and unpaid, 'test contracts: %s (paid booking), %s (to refund), %s (unpaid booking)' % (std.name, refunded.name, unpaid.name))
for c in std | refunded | unpaid:
    c.fee_ids.unlink()
    c.write({'fee_auto': True, 'fee_plan_standard': True, 'handover_date': False})
    c.action_load_project_fees()
check(len(std.fee_ids) == 4 and set(std.fee_ids.mapped('state')) == {'waiting'}, 'standard: 4 fee lines loaded, all waiting')
check(abs(std.fee_ids.filtered(lambda f: f.fee_kind == 'dld').amount - std.sale_price * 0.04) < 0.01, 'DLD = 4% of the sale price')
std.action_load_project_fees()
check(len(std.fee_ids) == 4, 'loading twice adds nothing')
refunded.state = 'refunded'
paid_fees_before = std.total_paid_fees
Fee._cron_fee_invoices()
paid_on = std._sgc_booking_paid_date()
booked = std.fee_ids.filtered(lambda f: f.timing == 'after_booking')
due = max(paid_on + timedelta(days=30), today) if paid_on else None
check(paid_on and all(f.invoice_id.state == 'posted' for f in booked), 'booking paid %s -> fees invoiced at once (%s)' % (paid_on, ', '.join(booked.invoice_id.mapped('name'))))
inv = booked.invoice_id[:1]
check(inv.invoice_date == today and inv.invoice_date_due == due and booked[:1].due_date == due, 'invoice dated today, due %s = line due (got %s / %s)' % (due, inv.invoice_date_due, booked[:1].due_date))
check(all(m.journal_id.company_id == m.company_id == (std.company_id or env.company) for m in booked.invoice_id), 'invoice in the contract company, own sales journal (%s)' % inv.journal_id.display_name)
check(all(Contract._sgc_is_fee_move(m) and m.sold_id == std for m in booked.invoice_id), 'fee invoices carry the contract and read as fees')
check(abs(sum(booked.invoice_id.mapped('amount_total')) - sum(booked.mapped('amount'))) < 0.01, 'invoice totals = fee amounts (no tax without a product)')
check(set(booked.mapped('state')) == {'invoiced'}, 'fee lines read Invoiced, not Overdue, on the day they are issued')
rak = std.fee_ids.filtered(lambda f: f.fee_kind == 'rak')
check(rak.state == 'waiting' and not rak.invoice_id, 'RAK fee waits for the handover date')
std._compute_total_paid_fees(); std._compute_collection_metrics()
check(abs(std.total_paid_fees - paid_fees_before) < 0.01, 'unpaid fee invoices do not change Collection %')
check(not refunded.fee_ids.invoice_id, 'refunded contract gets no fee invoice (%s)' % refunded.name)
check(not unpaid.fee_ids.filtered('due_date') and not unpaid.fee_ids.invoice_id, 'booking not paid -> no fee dated or invoiced (%s)' % unpaid.name)
lone = unpaid.fee_ids.filtered(lambda f: f.timing == 'after_booking')[:1]
lone.due_date = today
before = n_invoices()
Fee._cron_fee_invoices()
check(not lone.invoice_id and n_invoices() == before, 'hand-typed date does not bill an after-booking fee before the booking is paid')

# Handover: RAK follows the handover date while uninvoiced.
std.handover_date = today + timedelta(days=40)
Fee._cron_fee_invoices()
check(rak.due_date == std.handover_date and not rak.invoice_id, 'handover 40 days out -> RAK dated, not invoiced yet')
std.handover_date = today + timedelta(days=5)
Fee._cron_fee_invoices()
check(rak.due_date == std.handover_date and rak.invoice_id.state == 'posted', 'handover moved to 5 days out -> RAK re-dated and invoiced')

# A cancelled fee invoice is a decision: the cron does not re-issue it; the button can.
first = booked[:1]
first.invoice_id.button_draft(); first.invoice_id.button_cancel()
before = n_invoices()
Fee._cron_fee_invoices()
check(first.state == 'cancelled' and n_invoices() == before, 'cancelled fee invoice is not re-issued by the cron')
first.action_generate_invoice()
check(first.invoice_id.state == 'posted', 'Invoice button re-issues a cancelled fee')

# 3. Non-standard plan: fees carry their own date, invoiced when within a week.
unpaid.fee_ids.unlink()
unpaid.fee_plan_standard = False
unpaid.action_load_project_fees()
dated = unpaid.fee_ids.filtered(lambda f: f.timing == 'date')
check(len(dated) == 3 and all(f.due_date == unpaid.contract_date for f in dated), 'non-standard: 3 dated lines at the contract date, RAK stays at handover')
dated[:1].due_date = today + timedelta(days=60)
Fee._cron_fee_invoices()
check(not dated[:1].invoice_id and all(f.invoice_id.state == 'posted' for f in dated[1:]), 'due within a week -> invoiced; due in 60 days -> not yet')

# 4. One bad fee does not block the others.
bad, good = dated[:1], unpaid | std
bad.due_date = today
bad.product_id = env['product.product'].create({'name': 'fee check product', 'company_id': env['res.company'].search([('id', '!=', unpaid.company_id.id)], limit=1).id})
std.fee_ids.filtered(lambda f: f.fee_kind == 'admin').invoice_id.button_draft()
admin = std.fee_ids.filtered(lambda f: f.fee_kind == 'admin')
admin.invoice_id.button_cancel(); admin.invoice_id = False
Fee._cron_fee_invoices()
check(not bad.invoice_id and admin.invoice_id.state == 'posted', 'a failing fee (wrong-company product) is skipped, the others are invoiced')

env.cr.rollback()
print('ROLLED BACK |', 'ALL PASS' if ok else 'FAILURES')
sys.exit(0 if ok else 1)
