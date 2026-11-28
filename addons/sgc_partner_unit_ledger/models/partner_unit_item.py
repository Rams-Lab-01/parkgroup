from odoo import fields, models, tools


class PartnerUnitItem(models.Model):
    """One receivable journal item (invoice, credit note, receipt) with the unit it belongs to.

    A read-only SQL view: nothing is stored, so it can never drift from the accounts.
    The unit is the one Odoo already attributes (a receipt's own unit, else the invoice's), kept only
    when it is a purchased unit, i.e. it has a contract that is not cancelled. Anything else falls in
    the "Other" bucket, so a customer's items always add up to their receivable balance.
    """
    _name = 'partner.unit.item'
    _description = 'Buyer ledger item'
    _auto = False
    _order = 'property_id, date, id'

    partner_id = fields.Many2one('res.partner', string='Customer', readonly=True)
    property_id = fields.Many2one('property.details', string='Unit', readonly=True)
    unit_label = fields.Char(string='Unit', readonly=True)
    company_id = fields.Many2one('res.company', string='Company', readonly=True)
    company_currency_id = fields.Many2one('res.currency', readonly=True)
    date = fields.Date(readonly=True)
    date_maturity = fields.Date(string='Due Date', readonly=True)
    move_id = fields.Many2one('account.move', string='Journal Entry', readonly=True)
    payment_id = fields.Many2one('account.payment', string='Payment', readonly=True)
    name = fields.Char(string='Document', readonly=True)
    kind = fields.Selection([
        ('invoice', 'Invoice'),
        ('credit_note', 'Credit Note'),
        ('receipt', 'Receipt'),
        ('other', 'Other'),
    ], readonly=True)
    debit = fields.Monetary(currency_field='company_currency_id', readonly=True)
    credit = fields.Monetary(currency_field='company_currency_id', readonly=True)
    amount_residual = fields.Monetary(string='Open', currency_field='company_currency_id', readonly=True,
                                      help='Still to pay for an invoice (positive); still unallocated for a receipt (negative).')
    reconciled = fields.Boolean(readonly=True)
    matching_number = fields.Char(string='Matching', readonly=True)

    def action_open_document(self):
        """Open the receipt (or, for an invoice, the journal entry) behind this row."""
        self.ensure_one()
        return (self.payment_id or self.move_id).get_formview_action()

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute("""
            CREATE VIEW partner_unit_item AS (
                SELECT l.id AS id,
                       l.partner_id,
                       su.property_id AS property_id,
                       coalesce(d.name, 'Other (not a purchased unit)') AS unit_label,
                       l.company_id,
                       l.company_currency_id,
                       l.date,
                       l.date_maturity,
                       l.move_id,
                       l.payment_id,
                       m.name AS name,
                       CASE WHEN pay.id IS NOT NULL THEN 'receipt'
                            WHEN m.move_type = 'out_invoice' THEN 'invoice'
                            WHEN m.move_type = 'out_refund' THEN 'credit_note'
                            ELSE 'other' END AS kind,
                       l.debit,
                       l.credit,
                       l.amount_residual,
                       l.reconciled,
                       l.matching_number
                  FROM account_move_line l
                  JOIN account_account a ON a.id = l.account_id AND a.account_type = 'asset_receivable'
                  JOIN account_move m ON m.id = l.move_id
             LEFT JOIN account_payment pay ON pay.id = l.payment_id
             LEFT JOIN (SELECT DISTINCT property_id FROM sale_contract WHERE state <> 'cancelled') su
                    ON su.property_id = coalesce(pay.property_id, m.property_id)
             LEFT JOIN property_details d ON d.id = su.property_id
                 WHERE l.parent_state = 'posted'
                   AND l.partner_id IS NOT NULL
            )
        """)
