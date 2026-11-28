from odoo import _, fields, models, tools


class PartnerUnitSummary(models.Model):
    """One row per (customer, unit, company): what was invoiced, settled, still open and received but unallocated.

    The figures are the customer's own receivable items on the unit, so a customer's rows add up to
    their receivable balance. Items that are not on a purchased unit make the "Other" row. A unit the
    customer holds by contract but is not billed for (somebody else pays it) still gets a row, with
    zeros and 'Billed to' naming the payer.

    Receivable items only reconcile inside one company, so a unit that has items in two companies
    shows one row per company; that is also where a receipt booked in the wrong company shows up.
    """
    _name = 'partner.unit.summary'
    _description = 'Buyer ledger: balance per unit'
    _auto = False
    _order = 'partner_id, unit_label, id'

    partner_id = fields.Many2one('res.partner', string='Customer', readonly=True)
    property_id = fields.Many2one('property.details', string='Unit', readonly=True)
    unit_label = fields.Char(string='Unit', readonly=True)
    contract_id = fields.Many2one('sale.contract', string='Contract', readonly=True)
    buyer_id = fields.Many2one('res.partner', string='Buyer', readonly=True)
    billed_to_id = fields.Many2one('res.partner', string='Billed to', readonly=True)
    role = fields.Selection([
        ('buyer', 'Buyer'),
        ('joint', 'Joint buyer'),
        ('payer', 'Pays for another buyer'),
        ('other', 'No contract'),
    ], string='Role', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    currency_id = fields.Many2one('res.currency', readonly=True)
    sale_price = fields.Monetary(readonly=True)
    invoiced = fields.Monetary(help='Everything invoiced to the customer on this unit, to date and scheduled.', readonly=True)
    applied = fields.Monetary(string='Settled', help='Invoiced amount already settled by receipts or credit notes.', readonly=True)
    open_total = fields.Monetary(string='Open invoices', help='Invoiced but not yet settled, due or not.', readonly=True)
    open_now = fields.Monetary(string='Due now', help='Open on invoices already due.', readonly=True)
    not_yet_due = fields.Monetary(string='Not yet due', help='Open on invoices scheduled for later.', readonly=True)
    unallocated = fields.Monetary(string='Unallocated receipts', help='Received but not yet applied to an invoice.', readonly=True)
    net = fields.Monetary(string='Net balance', readonly=True,
                          help='Open invoices minus unallocated receipts. Positive: the customer owes. Negative: ahead.')
    contract_paid = fields.Monetary(string='Contract paid', help="Paid installments on the contract (the contract's own figure).", readonly=True)
    contract_balance = fields.Monetary(string='Contract balance', help='Sale price minus the contract paid.', readonly=True)

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        # id packs partner (23 bits), unit (20 bits) and company (10 bits) into 53 bits, the most the
        # web client can hold exactly; it stays the same for the same row, whatever else changes.
        self.env.cr.execute("""
            CREATE VIEW partner_unit_summary AS (
                WITH holders AS (
                    SELECT c.buyer_id AS partner_id, c.property_id FROM sale_contract c WHERE c.state <> 'cancelled'
                    UNION
                    SELECT c.joint_buyer_id, c.property_id FROM sale_contract c
                     WHERE c.joint_buyer_id IS NOT NULL AND c.state <> 'cancelled'
                ),
                contract_partners AS (
                    SELECT partner_id FROM holders
                    UNION
                    SELECT m.partner_id FROM account_move m WHERE m.sold_id IS NOT NULL AND m.state = 'posted'
                ),
                agg AS (
                    SELECT i.partner_id, i.property_id, i.company_id,
                           coalesce(sum(i.debit) FILTER (WHERE i.kind <> 'receipt'), 0) AS invoiced,
                           coalesce(sum(i.amount_residual) FILTER (WHERE i.amount_residual > 0), 0) AS open_total,
                           coalesce(sum(i.amount_residual) FILTER (
                               WHERE i.amount_residual > 0 AND coalesce(i.date_maturity, i.date) <= CURRENT_DATE), 0) AS open_now,
                           coalesce(-sum(i.amount_residual) FILTER (WHERE i.amount_residual < 0), 0) AS unallocated,
                           sum(i.amount_residual) AS net
                      FROM partner_unit_item i
                     WHERE i.partner_id IN (SELECT partner_id FROM contract_partners)
                  GROUP BY i.partner_id, i.property_id, i.company_id
                ),
                keys AS (
                    SELECT partner_id, property_id, company_id FROM agg
                    UNION
                    -- a unit held by contract with no items at all still gets its (zero) row
                    SELECT h.partner_id, h.property_id, d.company_id
                      FROM holders h
                      JOIN property_details d ON d.id = h.property_id
                     WHERE NOT EXISTS (SELECT 1 FROM agg a WHERE a.partner_id = h.partner_id AND a.property_id = h.property_id)
                )
                SELECT (k.partner_id::bigint << 30) + (coalesce(k.property_id, 0)::bigint << 10) + coalesce(k.company_id, 0)::bigint AS id,
                       k.partner_id,
                       k.property_id,
                       coalesce(d.name, 'Other (not a purchased unit)') AS unit_label,
                       ct.id AS contract_id,
                       ct.buyer_id AS buyer_id,
                       (SELECT m.partner_id FROM account_move m
                         WHERE m.sold_id = ct.id AND m.state = 'posted' AND m.move_type = 'out_invoice'
                         GROUP BY m.partner_id ORDER BY count(*) DESC, m.partner_id LIMIT 1) AS billed_to_id,
                       CASE WHEN ct.id IS NULL THEN 'other'
                            WHEN ct.buyer_id = k.partner_id THEN 'buyer'
                            WHEN ct.joint_buyer_id = k.partner_id THEN 'joint'
                            ELSE 'payer' END AS role,
                       k.company_id,
                       co.currency_id AS currency_id,
                       ct.sale_price,
                       coalesce(a.invoiced, 0) AS invoiced,
                       coalesce(a.invoiced, 0) - coalesce(a.open_total, 0) AS applied,
                       coalesce(a.open_total, 0) AS open_total,
                       coalesce(a.open_now, 0) AS open_now,
                       coalesce(a.open_total, 0) - coalesce(a.open_now, 0) AS not_yet_due,
                       coalesce(a.unallocated, 0) AS unallocated,
                       coalesce(a.net, 0) AS net,
                       ct.total_paid AS contract_paid,
                       ct.balance_due AS contract_balance
                  FROM keys k
             LEFT JOIN agg a ON a.partner_id = k.partner_id AND a.property_id IS NOT DISTINCT FROM k.property_id
                            AND a.company_id IS NOT DISTINCT FROM k.company_id
             LEFT JOIN property_details d ON d.id = k.property_id
             LEFT JOIN LATERAL (
                       -- the contract that names this customer first, else the latest live one on the unit
                       SELECT c.* FROM sale_contract c
                        WHERE c.property_id = k.property_id AND c.state <> 'cancelled'
                     ORDER BY coalesce(c.buyer_id = k.partner_id OR c.joint_buyer_id = k.partner_id, false) DESC, c.id DESC
                        LIMIT 1) ct ON TRUE
             LEFT JOIN res_company co ON co.id = k.company_id
            )
        """)

    def action_open_contract(self):
        """Open the contract of the unit (or the unit when it has no contract)."""
        self.ensure_one()
        if self.contract_id:
            res_model, res_id = 'sale.contract', self.contract_id.id
        elif self.property_id:
            res_model, res_id = 'property.details', self.property_id.id
        else:
            return False
        return {'type': 'ir.actions.act_window', 'res_model': res_model, 'res_id': res_id,
                'view_mode': 'form', 'target': 'current'}

    def action_open_items(self):
        """The receivable items of this customer on this unit (all of them, open and settled)."""
        self.ensure_one()
        action = self.env['ir.actions.act_window']._for_xml_id('sgc_partner_unit_ledger.action_partner_unit_item')
        action['name'] = _('%(partner)s - %(unit)s', partner=self.partner_id.display_name, unit=self.unit_label)
        action['domain'] = [('partner_id', '=', self.partner_id.id), ('property_id', '=', self.property_id.id),
                            ('company_id', '=', self.company_id.id)]
        action['context'] = {'search_default_open': 1}
        return action
