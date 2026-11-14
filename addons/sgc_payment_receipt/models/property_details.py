import re

from odoo import api, fields, models
from odoo.tools import html2plaintext

_AREA = re.compile(r'^(.+?)\s+([\d.,]+)\s*sqm\s*/\s*([\d.,]+)\s*sqft$', re.I)
_ROOM = re.compile(r'^(.+?)\s+(\d+)\s*x\s*(\d+)\)?$', re.I)


def parse_unit_description(text):
    """'ONE BEDROOM-1BHK | Suite 53.8 sqm / 579.1 sqft | ... | KITCHEN 2400 X 2400; BATH ...'
    -> {'title', 'areas': [(label, sqm, sqft)], 'rooms': [(name, 'W x D')], 'other': [str]}.
    Returns None when the text is not in that shape, so the caller prints it as typed."""
    out = {'title': '', 'areas': [], 'rooms': [], 'other': []}
    for i, part in enumerate(p.strip() for p in (text or '').split('|')):
        area = _AREA.match(part)
        if area:
            out['areas'].append(area.groups())
            continue
        rooms = [_ROOM.match(r.strip()) for r in part.split(';') if r.strip()]
        if rooms and all(rooms):
            out['rooms'] += [(' '.join(w.capitalize() for w in r.group(1).split()), '%s x %s' % (r.group(2), r.group(3))) for r in rooms]
        elif i == 0:
            out['title'] = part
        elif part:
            out['other'].append(part)
    return out if out['areas'] or out['rooms'] else None


def offer_fee_rows(price, reg_fee, reg_pct, admin_fee, oqood_fee, rules):
    """Fees printed on the Sales Offer: [(label, note, amount)].

    DLD / Registration is always a percentage of the Sale Price (never a fixed amount).
    Admin and Oqood are fixed amounts: the unit's own figure, else the project's fee rule,
    which is what a contract for that unit is charged. rules = {fee_kind: (amount_type, value)}."""
    def from_rule(kind):
        amount_type, value = rules.get(kind) or ('fixed', 0.0)
        return value if amount_type == 'fixed' else price * value / 100.0

    if reg_pct:
        reg = ('DLD / Registration Fee', '%g%% of the Sale Price' % reg_pct, price * reg_pct / 100.0)
    else:
        reg = ('DLD / Registration Fee', '', reg_fee or 0.0)
    rows = [
        reg,
        ('Oqood Fee', '', oqood_fee or from_rule('oqood')),
        ('Admin Fee', '', admin_fee or from_rule('admin')),
    ]
    return [(label, note, round(amount, 2)) for label, note, amount in rows if amount > 0]


class PropertyDetails(models.Model):
    _inherit = 'property.details'

    oqood_fee = fields.Monetary(
        string='Oqood Fee', currency_field='currency_id',
        help='Oqood (off-plan registration) charge for this unit, VAT included. '
             'Empty: the Sales Offer prints the Oqood amount of the project fee rules.')

    # Replaces the property module's onchange of the same name. Two differences:
    # a typed Admin Fee is kept when Admin Fee % is 0 (the original reset it to price x 0% = 0 on
    # every price change), and the Oqood and typed Admin fees are part of the total.
    @api.onchange('price', 'registration_fee_percentage', 'admin_fee_percentage', 'admin_fee', 'oqood_fee',
                  'is_maintenance_service', 'total_maintenance', 'is_extra_service', 'extra_service_cost')
    def _onchange_recompute_fees(self):
        for rec in self:
            rec.registration_fee = rec.price * rec.registration_fee_percentage / 100.0
            if rec.admin_fee_percentage:
                rec.admin_fee = rec.price * rec.admin_fee_percentage / 100.0
            total = rec.price + rec.registration_fee + rec.admin_fee + rec.oqood_fee
            if rec.is_maintenance_service:
                total += rec.total_maintenance
            if rec.is_extra_service:
                total += rec.extra_service_cost
            rec.total_customer_obligation = total

    def _sgc_offer_description(self):
        self.ensure_one()
        return parse_unit_description(html2plaintext(self.description or '').strip())

    def _sgc_offer_fees(self):
        self.ensure_one()
        # display-only lookup as sudo: whoever may print the unit may not read the project fee rules
        rules = {}
        for rule in self.project_id.sudo().fee_rule_ids:
            rules.setdefault(rule.fee_kind, (rule.amount_type, rule.value))
        return offer_fee_rows(self.sale_price or 0.0, self.registration_fee, self.registration_fee_percentage,
                              self.admin_fee, self.oqood_fee, rules)
