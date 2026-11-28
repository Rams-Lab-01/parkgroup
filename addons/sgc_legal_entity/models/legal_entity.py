from odoo import _, fields, models
from odoo.exceptions import UserError


class PropertyProject(models.Model):
    _inherit = 'property.project'

    legal_company_id = fields.Many2one(
        'res.company', string='Owning Legal Entity', tracking=True,
        help='Company whose books carry this project\'s sales: its installment invoices, receipts and '
             'escrow. Empty = the project\'s own company.')

    def _legal_company(self):
        self.ensure_one()
        return self.legal_company_id or self.company_id


class SaleContractInstallment(models.Model):
    _inherit = 'sale.contract.installment'

    def _generate_invoices(self, *args, **kwargs):
        """Re-enter per owning company, so the invoice AND the twin search run in the entity that
        PGRE bills (the base cron enters with the contract's company, which is Park Residency for
        every contract, and so raises a second invoice next to PGRE's)."""
        for line in self:
            project = line.contract_id.property_id.project_id
            owner = project and project._legal_company()
            target = line.with_company(owner) if owner and owner != self.env.company else line
            super(SaleContractInstallment, target)._generate_invoices(*args, **kwargs)
        return True


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _post(self, soft=True):
        wrong = []
        # A credit note that reverses an existing invoice is always allowed: it is how a wrong-company invoice is undone.
        for move in self.filtered(lambda m: m.move_type in ('out_invoice', 'out_refund') and m.sold_id
                                  and not m.reversed_entry_id):
            # Only the buyer's own billing belongs to the owner: PINV's commission invoice to the developer
            # (e.g. GJ) for the same contract is legitimately booked in PINV.
            if move.partner_id.commercial_partner_id != move.sold_id.buyer_id.commercial_partner_id:
                continue
            project = move.sold_id.property_id.project_id
            owner = project and project._legal_company()
            if owner and owner != move.company_id:
                wrong.append(_('%(move)s: %(project)s belongs to %(owner)s, not %(company)s',
                               move=move.display_name, project=project.name,
                               owner=owner.name, company=move.company_id.name))
        if wrong:
            raise UserError(_('Customer invoices must be booked in the company that owns the project.\n%s')
                            % '\n'.join(wrong))
        return super()._post(soft=soft)
