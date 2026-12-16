from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class HrVersion(models.Model):
    _inherit = 'hr.version'

    commission_eligible = fields.Boolean(
        'Commission Eligible', tracking=True, groups='hr.group_hr_user',
        help='Tick when this contract entitles the employee to commission on signed property sales.')
    commission_rate = fields.Float(
        'Own Deals %', digits=(5, 2), tracking=True, groups='hr.group_hr_user',
        help='Percentage of the sale price on every deal this employee closes.')
    commission_team_rate = fields.Float(
        'Team Deals %', digits=(5, 2), tracking=True, groups='hr.group_hr_user',
        help='Percentage of the sale price on every deal closed by someone who reports to this '
             'employee, directly or through another manager. Leave 0 for staff without a team.')

    def _get_whitelist_fields_from_template(self):
        return super()._get_whitelist_fields_from_template() + [
            'commission_eligible', 'commission_rate', 'commission_team_rate']

    @api.constrains('commission_eligible', 'commission_rate', 'commission_team_rate')
    def _check_commission_rates(self):
        for version in self.sudo():
            rates = (version.commission_rate, version.commission_team_rate)
            if any(rate < 0 or rate > 100 for rate in rates):
                raise ValidationError(_('A commission percentage must be between 0 and 100.'))
            if version.commission_eligible and not any(rates):
                raise ValidationError(_(
                    'Commission Eligible is ticked, so fill in Own Deals % or Team Deals %.'))
