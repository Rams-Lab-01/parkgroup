import re

from odoo import api, models, tools

_JUNK_LEAD = re.compile(r'^[^\d+]+')  # Excel ', lead-form "p:" ...
_SEPARATORS = re.compile(r'[\s\-.()]')
_NOT_ONE_NUMBER = re.compile(r'[A-Za-z/\\,;]')  # text or several numbers in one field


class ResPartner(models.Model):
    _inherit = 'res.partner'

    @api.model
    def _sgc_clean_email(self, email):
        """Lowercase, no stray spaces. Whatever cannot be normalised is kept (spaces removed)."""
        email = email.strip()
        compact = email if '<' in email else re.sub(r'\s+', '', email)
        return tools.email_normalize(compact) or compact

    @api.model
    def _sgc_clean_phone(self, phone, country=None):
        """E.164 (+971...) or, when the number cannot be read with certainty, the value untouched."""
        number = _JUNK_LEAD.sub('', phone)
        if _NOT_ONE_NUMBER.search(number) or number.count('+') > 1:
            return phone
        number = _SEPARATORS.sub('', number)
        if number.startswith('0') and not number.startswith('00') and len(number) >= 11:
            number = '+' + number[1:]  # '0971..., '0447... : a 0 typed where the + belongs (local UAE numbers are 10 digits)
        return self._phone_format_number(number, country or self.env.company.country_id, 'E164') or phone

    @api.model
    def _sgc_clean_name(self, name, person):
        """One space between words; a person typed ALL CAPS or all lowercase becomes Title Case."""
        name = ' '.join(name.split())
        return name.title() if person and (name.isupper() or name.islower()) else name

    @api.model
    def _sgc_format_vals(self, vals, person, country=None):
        vals = dict(vals)
        if vals.get('email'):
            vals['email'] = self._sgc_clean_email(vals['email'])
        if vals.get('phone'):
            vals['phone'] = self._sgc_clean_phone(vals['phone'], country)
        if vals.get('name'):
            vals['name'] = self._sgc_clean_name(vals['name'], person)
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        countries = self.env['res.country']
        vals_list = [
            self._sgc_format_vals(
                vals, person=not vals.get('is_company') and vals.get('type', 'contact') == 'contact',
                country=countries.browse(vals['country_id']) if vals.get('country_id') else None)
            for vals in vals_list]
        return super().create(vals_list)

    def write(self, vals):
        if any(key in vals for key in ('name', 'email', 'phone')):
            company = vals.get('is_company', any(self.mapped('is_company')))
            person = not company and vals.get('type', 'contact') == 'contact' \
                and all(t == 'contact' for t in self.mapped('type'))
            country = self.env['res.country'].browse(vals['country_id']) if vals.get('country_id') \
                else (self.country_id if len(self) == 1 else None)
            vals = self._sgc_format_vals(vals, person, country)
        return super().write(vals)

    @api.model
    def _sgc_format_existing(self, dry_run=True):
        """One-time clean-up of the contacts already in the database.

        Run from `odoo shell`: `env['res.partner']._sgc_format_existing()` only reports;
        `dry_run=False` writes (no chatter, no notification) and keeps nothing else. Returns
        (changes, unreadable): changes = [(partner id, field, old, new)], unreadable = [(partner id, phone)]
        for phones that could not be turned into +971/E.164 and were left as they are.
        """
        changes, unreadable = [], []
        for partner in self.with_context(active_test=False).search([]):
            person = not partner.is_company and partner.type == 'contact'
            old = {f: partner[f] for f in ('name', 'email', 'phone') if partner[f]}
            new = self._sgc_format_vals(old, person, partner.country_id)
            diff = {f: v for f, v in new.items() if v != old[f]}
            changes += [(partner.id, f, old[f], v) for f, v in diff.items()]
            if 'phone' in new and not re.fullmatch(r'\+\d{8,15}', new['phone']):
                unreadable.append((partner.id, old['phone']))
            if diff and not dry_run:
                partner.with_context(tracking_disable=True).write(diff)
        return changes, unreadable
