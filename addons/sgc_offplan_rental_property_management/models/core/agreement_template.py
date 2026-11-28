# -*- coding: utf-8 -*-
import re
from odoo import api, fields, models

_TEMPLATE_VAR_RE = re.compile(r'\{\{\s*(\d+)\s*\}\}')


class AgreementTemplate(models.Model):
    _name = 'agreement.template'
    _inherit = ['mail.thread', 'mail.activity.mixin', 'sgc.critical.audit.mixin']
    _description = 'Agreement Template'
    _order = 'name'

    name = fields.Char(string='Template Name', required=True)
    description = fields.Text(string='Description')
    content = fields.Html(string='Content')
    active = fields.Boolean(string='Active', default=True)
    company_id = fields.Many2one('res.company', string='Company', default=lambda self: self.env.company)
    model = fields.Char(string='Related Model')
    agreement = fields.Html(string='Agreement', required=True)
    template_variable_ids = fields.One2many(
        'agreement.template.variable', 'template_id', string='Template Variables'
    )
    # Project binding — when set, the template is used only for contracts whose
    # property belongs to one of the listed projects or sub-projects.  When empty
    # the template is the system-wide default for its *model*.
    project_ids = fields.Many2many(
        'property.project',
        string='Projects',
        relation='agreement_template_property_project_rel',
        help='Restrict this template to contracts on properties in these projects. '
             'Leave empty for a model-wide default template.',
    )
    sub_project_ids = fields.Many2many(
        'property.sub.project',
        string='Sub-Projects',
        relation='agreement_template_property_sub_project_rel',
        help='Restrict this template to contracts on properties in these sub-projects. '
             'Checked in addition to project_ids.',
    )

    def action_preview(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': 'Preview Agreement',
            'res_model': 'agreement.template',
            'view_mode': 'form',
            'res_id': self.id,
            'target': 'new',
        }

    @api.model
    def _resolve_for_property(self, property_details, model=None):
        """Return the best-matching agreement template for a property.

        Resolution order:
        1. A template whose project_ids or sub_project_ids contains the
           property's project/sub-project and whose model matches *model*
           (or is empty).
        2. A model-wide default template (project_ids empty) for *model*.
        Returns ``self.env['agreement.template']`` (empty record) when nothing
        matches.
        """
        if not property_details or not property_details.exists():
            return self.env['agreement.template'].browse()
        project_id = property_details.project_id.id
        sub_project_id = property_details.sub_project_id.id
        domain = [('active', '=', True)]
        if model:
            domain.append(('model', '=', model))
        # 1 — project/sub-project-specific template
        project_domain = list(domain)
        if project_id:
            project_domain.append(('project_ids', 'in', [project_id]))
        if sub_project_id:
            project_domain.append(('sub_project_ids', 'in', [sub_project_id]))
        tmpl = self.search(project_domain, order='id desc', limit=1)
        if tmpl:
            return tmpl
        # 2 — model-wide default template
        return self.search(
            domain + [('project_ids', '=', False), ('sub_project_ids', '=', False)],
            order='id desc', limit=1,
        )

    def _render_with_variables(self, record):
        """Render the template *agreement* HTML replacing every ``{{N}}``
        placeholder with the value of the matching named variable.

        Each ``agreement.template.variable`` has a ``name`` of the form
        ``{{N}}`` (e.g. ``{{1}}``).  The placeholder is replaced with the
        variable's resolved field value or free text.  Placeholders without
        a matching variable are left untouched.
        """
        self.ensure_one()
        body = self.agreement or ''
        if not self.template_variable_ids:
            return body
        # Build lookup: {{N}} -> resolved value
        var_values = {}
        for var in self.template_variable_ids:
            if var.name:
                var_values[var.name] = var._resolve_value(record) or ''

        def _repl(match):
            key = '{{%s}}' % match.group(1).strip()
            return var_values.get(key, match.group(0))

        return _TEMPLATE_VAR_RE.sub(_repl, body)

    @api.model
    def _resolve_contract_template(self, contract):
        """Convenience entry — returns the rendered agreement HTML for a
        *sale.contract* or *property.vendor* record, or an empty string when
        no template applies."""
        if not contract or not contract.exists():
            return ''
        prop = contract.property_id
        if not prop:
            return ''
        tmpl = self._resolve_for_property(prop, model=contract._name)
        if not tmpl:
            tmpl = self._resolve_for_property(prop, model='sale.contract')
        if not tmpl:
            return ''
        return tmpl._render_with_variables(contract)


class AgreementTemplateVariable(models.Model):
    _name = 'agreement.template.variable'
    _inherit = ['sgc.critical.audit.mixin']
    _description = 'Agreement Template Variable'
    _order = 'name'

    # Entry 52 scope: how a template resolves its variables. Line -> exempt.
    _audit_watched_fields = frozenset({
        'template_id', 'name', 'field_type', 'model', 'field_name',
        'free_text', 'demo',
    })
    _audit_unlink_requires_reason = False

    template_id = fields.Many2one('agreement.template', string='Template', required=True, ondelete='cascade')
    name = fields.Char(string='Variable Name', required=True)
    field_type = fields.Selection([
        ('field', 'Field'),
        ('free_text', 'Free Text'),
    ], string='Field Type', required=True, default='field')
    model = fields.Char(string='Model')
    field_name = fields.Char(string='Field Name')
    free_text = fields.Char(string='Free Text')
    demo = fields.Char(string='Demo Value')

    def _resolve_value(self, record):
        """Resolve the variable's value for *record*.

        For ``field_type == 'free_text'`` the static ``free_text`` is returned.
        For ``field_type == 'field'`` the ``field_name`` is a dotted path
        (e.g. ``buyer_id.name`` or ``property_id.name``) resolved against
        *record*.  If the variable's declared ``model`` differs from the
        record's model, the resolver first tries to navigate from common
        bridge fields (``property_id``, ``sale_contract_id``, etc.) to the
        matching model.
        """
        self.ensure_one()
        if self.field_type == 'free_text':
            return self.free_text or ''
        if not self.field_name or not record:
            return ''
        root = record
        if root._name != self.model:
            for attr in ('property_id', 'sale_contract_id', 'vendor_id',
                         'partner_id', 'company_id'):
                if attr in root._fields and root._fields[attr].get('model') == self.model:
                    root = getattr(root, attr)
                    break
        parts = self.field_name.split('.')
        val = root
        for part in parts:
            if val is None:
                break
            if isinstance(val, models.BaseModel):
                if part not in val:
                    val = None
                    break
                val = val[part]
            elif hasattr(val, part):
                val = getattr(val, part)
            else:
                val = None
                break
        if isinstance(val, models.BaseModel):
            return val.display_name or ''
        if val is None:
            return ''
        return str(val)
