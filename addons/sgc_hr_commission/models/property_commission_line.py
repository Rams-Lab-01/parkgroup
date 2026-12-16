from contextlib import contextmanager

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.addons.sgc_offplan_rental_property_management.services.sgc_audit_internal_service import (
    SgcAuditInternalService)

OVERRIDE_GROUP = 'sgc_sales_compliance_gate.group_commission_override'
# What HR decides on a line: who is paid, on what basis and at which rate.
HR_LOCKED = (
    'contract_id', 'partner_id', 'category', 'computation_type', 'base_line_id', 'commission_percentage',
    'commission_fixed_amount', 'from_hr', 'hr_version_id', 'hr_generated', 'hr_override_reason')


class PropertyCommissionLine(models.Model):
    _inherit = 'property.commission.line'

    from_hr = fields.Boolean(
        'Rate from HR', readonly=True, copy=False,
        help='The beneficiary is an employee: the rate comes from their HR contract.')
    hr_version_id = fields.Many2one(
        'hr.version', 'HR Contract', readonly=True, copy=False, ondelete='set null', index='btree_not_null')
    hr_generated = fields.Boolean(readonly=True, copy=False)
    hr_override_reason = fields.Char(
        'Override Reason', copy=False,
        help='Why this line differs from the HR contract. Only a commission override approver can fill it in.')
    can_override_hr = fields.Boolean(compute='_compute_can_override_hr')

    @api.depends_context('uid')
    def _compute_can_override_hr(self):
        self.can_override_hr = self._can_override_hr()

    def _can_override_hr(self):
        return self.env.su or self.env.user.has_group(OVERRIDE_GROUP)

    @contextmanager
    def _audited(self, reason):
        """The suite refuses to change a commission rate, or delete a line,
        without a reason in the critical audit log. Give it one."""
        service = SgcAuditInternalService(self.env)
        keys = [(line._name, line.id) for line in self]
        for key in keys:
            service.register_reason(*key, reason)
            service.guard_begin(*key)
        try:
            yield
        finally:
            for key in keys:
                service.guard_end(*key)
                service.consume_reason(*key)

    @api.model
    def _hr_terms(self, partner, contract):
        """Line values from the HR contract of ``partner``. None when the
        partner is not an employee, {} when HR gives them no commission."""
        employee = partner and self.env['hr.employee'].sudo().search(
            [('work_contact_id', '=', partner.id)], limit=1)
        return contract._hr_commission_terms(employee) if employee else None

    @api.onchange('partner_id')
    def _onchange_partner_id_hr_rate(self):
        for line in self:
            terms = self._hr_terms(line.partner_id._origin, line.contract_id)
            line.from_hr = terms is not None
            line.update({k: v for k, v in (terms or {}).items() if k != 'hr_version_id'})

    def _with_hr_terms(self, vals, partner, contract):
        """``vals`` with the HR rate on top, whatever was typed."""
        terms = self._hr_terms(partner, contract)
        if terms is None:
            return dict(vals, from_hr=False, hr_version_id=False, hr_generated=False)
        if vals.get('hr_override_reason') and self._can_override_hr():
            return dict(vals, from_hr=True, hr_generated=False)
        if not terms:
            raise UserError(_(
                'HR has not set a commission on the contract of %s. Ask HR to fill in Commission on the '
                'Payroll tab of the employee first.', partner.name))
        return dict(vals, **terms, from_hr=True, hr_generated=False, hr_override_reason=False)

    def _post_override(self):
        for line in self:
            line.contract_id.message_post(body=_(
                'Commission set by hand instead of from the HR contract: %(line)s. Reason: %(reason)s',
                line=line.display_name, reason=line.hr_override_reason))

    @api.model_create_multi
    def create(self, vals_list):
        if self.env.su:
            return super().create(vals_list)
        Partner, Contract = self.env['res.partner'], self.env['sale.contract']
        lines = super().create([self._with_hr_terms(
            vals, Partner.browse(vals.get('partner_id')),
            Contract.browse(vals.get('contract_id') or self.env.context.get('default_contract_id')),
        ) for vals in vals_list])
        lines.filtered('hr_override_reason')._post_override()
        return lines

    def _changes_hr_terms(self, vals):
        self.ensure_one()
        stored = self.sudo()
        return any(
            name in vals and self._fields[name].convert_to_cache(vals[name], self)
            != self._fields[name].convert_to_cache(stored[name], self)
            for name in HR_LOCKED)

    def write(self, vals):
        if self.env.su:
            return super().write(vals)
        touched = self.filtered(lambda line: line.from_hr and line._changes_hr_terms(vals))
        for line in self - touched:
            partner = self.env['res.partner'].browse(vals.get('partner_id'))
            if partner and partner != line.partner_id:  # a hand-typed line may not become an employee line
                terms = line._with_hr_terms(vals, partner, line.contract_id)
                if terms['from_hr']:
                    raise UserError(_(
                        '%s is an employee: delete this line and add a new one, so the rate comes from HR.',
                        partner.name))
        if not touched:
            return super().write(vals)
        if not self._can_override_hr():
            raise UserError(_(
                'The commission of %s comes from their HR contract and cannot be edited here. If the rate is '
                'wrong, HR corrects it on the employee contract, then press Fill from HR Contracts. A one-off '
                'exception needs the Finance Manager, the GCFO or the CEO.',
                ', '.join(touched.partner_id.mapped('name'))))
        for line in touched:
            reason = vals.get('hr_override_reason', line.hr_override_reason)
            if not reason:
                raise UserError(_('Fill in the Override Reason to change a commission that comes from HR.'))
            with line._audited(reason):
                super(PropertyCommissionLine, line).write(vals)
            line._post_override()
        return super(PropertyCommissionLine, self - touched).write(vals) if self - touched else True

    def unlink(self):
        locked = self.filtered('from_hr')
        if locked and not self._can_override_hr():
            raise UserError(_(
                'The commission of %s comes from their HR contract and cannot be deleted here.',
                ', '.join(locked.partner_id.mapped('name'))))
        return super().unlink()
