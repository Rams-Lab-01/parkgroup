# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
import base64
import functools
from datetime import date

from markupsafe import Markup

from odoo import fields, models
from odoo.tools import file_open

# The print server has none of these faces installed, so they are embedded in
# the page - the same pair the Annual Report prints with: Caladea for figures
# (PRSerif) and Noto Sans for the text (PRSans).
STATEMENT_FONTS = (
    ('PRSerif', 400, 'Caladea-Regular'), ('PRSerif', 700, 'Caladea-Bold'),
    ('PRSans', 400, 'NS-Regular'), ('PRSans', 600, 'NS-SemiBold'),
    ('PRSans', 700, 'NS-Bold'),
)


@functools.lru_cache(maxsize=None)
def _statement_font_css():
    """@font-face rules with the font files inlined, read once per worker."""
    rules = []
    for family, weight, name in STATEMENT_FONTS:
        try:
            with file_open(
                'sgc_offplan_rental_property_management/static/fonts/%s.ttf' % name,
                'rb',
            ) as handle:
                data = base64.b64encode(handle.read()).decode()
        except (FileNotFoundError, OSError):
            continue
        rules.append(
            "@font-face{font-family:'%s';font-weight:%s;font-style:normal;"
            "src:url(data:font/ttf;base64,%s) format('truetype');}"
            % (family, weight, data))
    return Markup('\n').join(Markup(rule) for rule in rules)


# Row status -> (label, badge suffix). The suffix maps onto the shared
# property-management report palette (o_pmg_badge-<suffix>).
INSTALLMENT_STATEMENT_ROW_STATUS = {
    'paid': ('Paid', 'green'),
    'partial': ('Partial', 'amber'),
    'overdue': ('Overdue', 'red'),
    'advance': ('Advance', 'indigo'),
    'due': ('Due', 'blue'),
    'pending': ('Pending', 'gray'),
}

# Contract status -> (label, badge suffix). These are the four statuses the
# statement reports on: Partial, Paid, Overdue and Advance.
INSTALLMENT_STATEMENT_CONTRACT_STATUS = {
    'paid': ('Paid', 'green'),
    'partial': ('Partial', 'amber'),
    'overdue': ('Overdue', 'red'),
    'advance': ('Advance', 'indigo'),
    'pending': ('Pending', 'gray'),
    'no_plan': ('No Plan', 'gray'),
}


class SaleContractInstallmentStatement(models.Model):
    """Installment statement data for the Installment Payment Plan report.

    The report is a customer facing statement: it lists every installment of
    the agreed payment plan, what has been billed, what has actually been
    received, when the last payment landed, the status of each line and the
    running balance. Everything is computed here (Python) rather than in the
    template, so the numbers in the table, the column totals, the closing
    balance and the scorecard can never drift apart.
    """

    _inherit = 'sale.contract'

    def _installment_statement_font_css(self):
        """The premium print faces, embedded in the page.

        Callable from QWeb: the print server has no Caladea / Noto Sans
        installed and wkhtmltopdf cannot fetch fonts by URL.
        """
        return _statement_font_css()

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _installment_statement_last_payment(self, line):
        """The date of the LAST payment made against one installment.

        An installment is often settled over several receipts. The statement
        shows one date only - the most recent payment date - so the column
        answers "when did we last get money for this line".

        The counterpart lines of the reconciliations carry the date of the
        payment that cleared the invoice; the most recent one wins.
        """
        inv = line.invoice_id.sudo()
        dates = []
        if inv and inv.state == 'posted':
            counterparts = (inv.line_ids.mapped('matched_debit_ids')
                            | inv.line_ids.mapped('matched_credit_ids'))
            dates = [c.max_date for c in counterparts if c.max_date]
        if dates:
            return max(dates)
        if line.state == 'paid' and line.payment_date:
            return line.payment_date
        return False

    def _installment_statement_row_status(self, line, amount, paid, today):
        """Status of a single installment line.

        Paid      - the line is fully settled
        Advance   - the line was settled ahead of its due date
        Partial   - part of the line has been received
        Overdue   - the due date has passed and the line is not settled
        Due       - invoiced, due date not yet reached
        Pending   - scheduled, not invoiced yet
        """
        if amount and paid + 0.005 >= amount:
            if line.due_date and line.due_date > today:
                return 'advance'
            return 'paid'
        if paid > 0.005:
            return 'partial'
        if line.due_date and line.due_date < today:
            return 'overdue'
        if line.state == 'invoiced':
            return 'due'
        return 'pending'

    @staticmethod
    def _installment_statement_bucket(due_date, today):
        """Ageing bucket of an outstanding line."""
        if not due_date or due_date >= today:
            return 'not_due'
        days = (today - due_date).days
        if days <= 30:
            return 'b1_30'
        if days <= 60:
            return 'b31_60'
        if days <= 90:
            return 'b61_90'
        return 'b90plus'

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------
    def _installment_statement_data(self):
        """Build the whole installment statement payload.

        Returns a dict with:
            rows       - one dict per installment, in plan order
            totals     - the column totals and the closing running balance
            scorecard  - contract level figures for the scorecard
            buckets    - ageing of the outstanding balance
        """
        self.ensure_one()
        today = fields.Date.context_today(self)

        lines = self.installment_ids.sudo().filtered(lambda l: l.state != 'cancelled')
        lines = lines.sorted(
            key=lambda l: (l.sequence or 0, l.due_date or date.min, l.id))

        rows = []
        running = 0.0
        total_invoiced = 0.0
        total_paid = 0.0
        invoiced_posted = 0.0
        due_to_date = 0.0
        last_payment = False
        counts = {'paid': 0, 'partial': 0, 'overdue': 0, 'advance': 0, 'due': 0,
                  'pending': 0}
        overdue_amount = 0.0
        overdue_count = 0
        buckets = {'not_due': 0.0, 'b1_30': 0.0, 'b31_60': 0.0, 'b61_90': 0.0,
                   'b90plus': 0.0}
        bucket_counts = {'not_due': 0, 'b1_30': 0, 'b31_60': 0, 'b61_90': 0,
                         'b90plus': 0}

        for index, line in enumerate(lines, start=1):
            amount = line.amount or 0.0
            inv = line.invoice_id.sudo()
            paid = 0.0
            if inv and inv.state == 'posted':
                # Same formula as the contract payment monitor, so the report
                # and the dashboard always agree on the collected amount.
                paid = min(max(amount - (inv.amount_residual or 0.0), 0.0), amount)
                invoiced_posted += inv.amount_total

            payment_date = self._installment_statement_last_payment(line)
            if payment_date and (not last_payment or payment_date > last_payment):
                last_payment = payment_date

            if line.due_date and line.due_date <= today:
                due_to_date += amount

            running += amount - paid
            total_invoiced += amount
            total_paid += paid

            status = self._installment_statement_row_status(line, amount, paid, today)
            counts[status] = counts.get(status, 0) + 1

            outstanding = amount - paid
            overdue_days = 0
            if line.due_date and line.due_date < today:
                overdue_days = (today - line.due_date).days

            if outstanding > 0.005:
                if status == 'overdue':
                    overdue_amount += outstanding
                    overdue_count += 1
                bucket = self._installment_statement_bucket(line.due_date, today)
                buckets[bucket] += outstanding
                bucket_counts[bucket] += 1

            rows.append({
                'id': line.id,
                'index': index,
                'sequence': line.sequence,
                'name': line.name or '',
                'due_date': line.due_date,
                'percentage': line.percentage,
                'amount': amount,
                'paid': paid,
                'outstanding': outstanding,
                'payment_date': payment_date,
                'invoice_ref': inv.name if inv else False,
                'invoice_state': inv.state if inv else False,
                'invoice_raised': bool(inv),
                'status': status,
                'status_label': INSTALLMENT_STATEMENT_ROW_STATUS.get(
                    status, (status.title(), 'gray'))[0],
                'status_badge': INSTALLMENT_STATEMENT_ROW_STATUS.get(
                    status, (status.title(), 'gray'))[1],
                'overdue_days': overdue_days,
                'balance': running,
            })

        # ------------------------------------------------------------------
        # Contract status: Partial / Paid / Overdue / Advance
        # ------------------------------------------------------------------
        outstanding_total = total_invoiced - total_paid

        # Ageing of what is still due, ready for the scorecard table.
        bucket_rows = []
        for key, label in (
            ('not_due', 'Not yet due'),
            ('b1_30', '1 - 30 days overdue'),
            ('b31_60', '31 - 60 days overdue'),
            ('b61_90', '61 - 90 days overdue'),
            ('b90plus', 'Over 90 days overdue'),
        ):
            amount = buckets[key]
            bucket_rows.append({
                'key': key,
                'label': label,
                'amount': amount,
                'count': bucket_counts[key],
                'share': (amount / outstanding_total * 100.0) if outstanding_total > 0.005 else 0.0,
            })

        if not lines:
            contract_status = 'no_plan'
        elif outstanding_total <= 0.005:
            contract_status = 'paid'
        elif total_paid > due_to_date + 0.005:
            # More collected than has fallen due: the buyer is ahead.
            contract_status = 'advance'
        elif overdue_count:
            contract_status = 'overdue'
        else:
            contract_status = 'partial'

        status_label, status_badge = INSTALLMENT_STATEMENT_CONTRACT_STATUS.get(
            contract_status, (contract_status.title(), 'gray'))

        collection_pct = 0.0
        if total_invoiced:
            collection_pct = (total_paid / total_invoiced) * 100.0

        totals = {
            'count': len(rows),
            'total_invoiced': total_invoiced,
            'total_paid': total_paid,
            'outstanding': outstanding_total,
            'closing_balance': running,
            'total_percentage': sum(r['percentage'] for r in rows),
            'first_due_date': min(
                (r['due_date'] for r in rows if r['due_date']), default=False),
            'last_due_date': max(
                (r['due_date'] for r in rows if r['due_date']), default=False),
        }

        scorecard = {
            'contract_value': self.sale_price or 0.0,
            'total_invoiced': total_invoiced,
            'total_paid': total_paid,
            'outstanding': outstanding_total,
            'closing_balance': running,
            'collection_pct': collection_pct,
            'status': contract_status,
            'status_label': status_label,
            'status_badge': status_badge,
            'last_payment_date': last_payment,
            'overdue_count': overdue_count,
            'overdue_amount': overdue_amount,
            'invoiced_posted': invoiced_posted,
            'fees_paid': self.total_paid_fees or 0.0,
            'received_total': self.total_paid or 0.0,
            'balance_due': self.balance_due or 0.0,
            'due_to_date': due_to_date,
            'paid_count': counts.get('paid', 0) + counts.get('advance', 0),
            'partial_count': counts.get('partial', 0),
            'overdue_lines': counts.get('overdue', 0),
        }

        return {
            'rows': rows,
            'totals': totals,
            'scorecard': scorecard,
            'buckets': buckets,
            'bucket_counts': bucket_counts,
            'bucket_rows': bucket_rows,
            'counts': counts,
        }
