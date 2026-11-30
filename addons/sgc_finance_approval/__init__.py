from . import models


def post_init_hook(env):
    # records that already left draft never went through the approval: mark
    # them "not required" instead of showing them as waiting
    env.cr.execute("UPDATE account_move SET sgc_approval_state = 'exempt' WHERE state != 'draft'")
    env.cr.execute("UPDATE account_payment SET sgc_approval_state = 'exempt' WHERE state != 'draft'")
    env['ir.config_parameter'].sudo().set_param('sgc_finance_approval.cfo_threshold', '100000')
    # off until the reviewers are onboarded: set to 'True' to hold postings for approval
    env['ir.config_parameter'].sudo().set_param('sgc_finance_approval.enabled', 'False')
