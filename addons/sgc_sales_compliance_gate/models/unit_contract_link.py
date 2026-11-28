# -*- coding: utf-8 -*-
# Copyright 2026 SGC TECH AI
# Part of SGC Odoo Suite. See LICENSE file for full copyright and licensing details.
"""``sgc.unit.contract.link`` - pull the contract details onto a payment or invoice.

The unit is chosen through ``manual_property_id`` (provided by
``sgc_unit_link``), which already wins over the derived attribution. Choosing a
unit resolves the sale contract that governs it, and the buyer, joint buyer and
property details are suggested from that contract.

Following the house convention the fields stay **plain and manually
overridable** - they are not computed and not readonly - so a finance user can
correct anything the contract does not carry.
"""

from odoo import _, api, fields, models


class SgcUnitContractLink(models.AbstractModel):
    _name = 'sgc.unit.contract.link'
    _description = 'Contract-driven auto-fill for payments and invoices'

    # ------------------------------------------------------------------
    # The link
    # ------------------------------------------------------------------
    sgc_sale_contract_id = fields.Many2one(
        'sale.contract',
        string='Property Contract',
        ondelete='set null',
        index=True,
        copy=False,
    )
    sgc_joint_buyer_id = fields.Many2one(
        'res.partner',
        string='Joint Buyer',
        ondelete='set null',
        copy=False,
    )
    sgc_contract_reference = fields.Char(
        string='Contract Reference',
        copy=False,
    )

    # ------------------------------------------------------------------
    # Buyer identity
    # ------------------------------------------------------------------
    sgc_buyer_name = fields.Char(string='Buyer Name', copy=False)
    sgc_buyer_nationality_id = fields.Many2one('res.country', string='Buyer Nationality', copy=False)
    sgc_buyer_passport_no = fields.Char(string='Buyer Passport No.', copy=False)
    sgc_buyer_emirates_id = fields.Char(string='Buyer Emirates ID', copy=False)
    sgc_buyer_address = fields.Char(string='Buyer Address', copy=False)
    sgc_buyer_mobile = fields.Char(string='Buyer Mobile', copy=False)
    sgc_buyer_email = fields.Char(string='Buyer Email', copy=False)

    # ------------------------------------------------------------------
    # Joint buyer identity
    # ------------------------------------------------------------------
    sgc_joint_buyer_name = fields.Char(string='Joint Buyer Name', copy=False)
    sgc_joint_buyer_nationality_id = fields.Many2one('res.country', string='Joint Buyer Nationality', copy=False)
    sgc_joint_buyer_passport_no = fields.Char(string='Joint Buyer Passport No.', copy=False)
    sgc_joint_buyer_address = fields.Char(string='Joint Buyer Address', copy=False)
    sgc_joint_buyer_mobile = fields.Char(string='Joint Buyer Mobile', copy=False)
    sgc_joint_buyer_email = fields.Char(string='Joint Buyer Email', copy=False)

    # ------------------------------------------------------------------
    # Property
    # ------------------------------------------------------------------
    sgc_seller_company_name = fields.Char(string='Seller', copy=False)
    sgc_plot_number = fields.Char(string='Plot / Unit Number', copy=False)
    sgc_unit_type_code = fields.Char(string='Unit Type', copy=False)
    sgc_unit_size_sqft = fields.Float(string='Unit Size (sq ft)', copy=False)
    sgc_sale_price = fields.Monetary(string='Sale Price', currency_field='sgc_currency_id', copy=False)
    sgc_currency_id = fields.Many2one(
        'res.currency',
        string='Currency',
        default=lambda self: self.env.company.currency_id,
    )

    # ------------------------------------------------------------------
    # Pulling
    # ------------------------------------------------------------------
    def _sgc_contract_value(self, contract, field_name, default=False):
        """Read a contract field that only exists on some versions of the spine."""
        if not contract or field_name not in contract._fields:
            return default
        return contract[field_name] or default

    def _sgc_partner_identity(self, partner):
        """The identity of a party, preferring the KYC-verified data.

        The KYC application is what the party actually signed for, so its
        passport, Emirates ID and nationality are the authoritative values.
        The contract snapshot, when the spine carries one, wins over them.
        """
        if not partner:
            return {}
        # Odoo 19 dropped res.partner.mobile; the number lives on phone now.
        phone = ''
        for field_name in ('mobile', 'phone'):
            if field_name in partner._fields and partner[field_name]:
                phone = partner[field_name]
                break
        data = {
            'name': partner.name or '',
            'nationality_id': partner.x_nationality_id.id if 'x_nationality_id' in partner._fields and partner.x_nationality_id else False,
            'passport_no': partner.x_passport_number if 'x_passport_number' in partner._fields and partner.x_passport_number else '',
            'emirates_id': partner.x_emirates_id if 'x_emirates_id' in partner._fields and partner.x_emirates_id else '',
            'address': ' '.join(p for p in (partner.street, partner.city) if p),
            'mobile': phone,
            'email': partner.email or '',
        }
        if not data['nationality_id'] and partner.country_id:
            data['nationality_id'] = partner.country_id.id
        return data

    def _sgc_pull_contract_data(self, contract):
        """Everything that can be filled from the contract, as a dict."""
        data = {}
        if not contract:
            return data

        service = self.env['sgc.compliance.service']
        buyer, joint = False, False
        labels = service.contract_buyer_labels(contract)
        for partner, role in labels:
            if role == _('Joint buyer'):
                joint = partner
            else:
                buyer = partner

        buyer_data = self._sgc_partner_identity(buyer)
        joint_data = self._sgc_partner_identity(joint)

        # The contract snapshot wins where the spine carries one.
        buyer_data.update({
            'name': self._sgc_contract_value(contract, 'buyer_name', buyer_data.get('name')),
            'nationality_id': self._sgc_contract_value(contract, 'buyer_nationality_id', buyer_data.get('nationality_id')),
            'passport_no': self._sgc_contract_value(contract, 'buyer_passport_no', buyer_data.get('passport_no')),
            'emirates_id': self._sgc_contract_value(contract, 'buyer_emirates_id', buyer_data.get('emirates_id')),
            'address': self._sgc_contract_value(contract, 'buyer_address', buyer_data.get('address')),
            'mobile': self._sgc_contract_value(contract, 'buyer_mobile', buyer_data.get('mobile')),
            'email': self._sgc_contract_value(contract, 'buyer_email', buyer_data.get('email')),
        })
        joint_data.update({
            'name': self._sgc_contract_value(contract, 'joint_buyer_name', joint_data.get('name')),
            'nationality_id': self._sgc_contract_value(contract, 'joint_buyer_nationality_id', joint_data.get('nationality_id')),
            'passport_no': self._sgc_contract_value(contract, 'joint_buyer_passport_no', joint_data.get('passport_no')),
            'address': self._sgc_contract_value(contract, 'joint_buyer_address', joint_data.get('address')),
            'mobile': self._sgc_contract_value(contract, 'joint_buyer_mobile', joint_data.get('mobile')),
            'email': self._sgc_contract_value(contract, 'joint_buyer_email', joint_data.get('email')),
        })

        data.update({
            'sgc_sale_contract_id': contract.id,
            'sgc_joint_buyer_id': joint.id if joint else False,
            'sgc_contract_reference': contract.name or '',
            'sgc_buyer_name': buyer_data.get('name') or '',
            'sgc_buyer_nationality_id': buyer_data.get('nationality_id') or False,
            'sgc_buyer_passport_no': buyer_data.get('passport_no') or '',
            'sgc_buyer_emirates_id': buyer_data.get('emirates_id') or '',
            'sgc_buyer_address': buyer_data.get('address') or '',
            'sgc_buyer_mobile': buyer_data.get('mobile') or '',
            'sgc_buyer_email': buyer_data.get('email') or '',
            'sgc_joint_buyer_name': joint_data.get('name') or '',
            'sgc_joint_buyer_nationality_id': joint_data.get('nationality_id') or False,
            'sgc_joint_buyer_passport_no': joint_data.get('passport_no') or '',
            'sgc_joint_buyer_address': joint_data.get('address') or '',
            'sgc_joint_buyer_mobile': joint_data.get('mobile') or '',
            'sgc_joint_buyer_email': joint_data.get('email') or '',
            'sgc_seller_company_name': self._sgc_contract_value(contract, 'seller_company_name', ''),
            'sgc_plot_number': self._sgc_contract_value(contract, 'plot_number', ''),
            'sgc_unit_type_code': self._sgc_contract_value(contract, 'unit_type_code', ''),
            'sgc_unit_size_sqft': self._sgc_contract_value(contract, 'unit_size_sqft', 0.0),
            'sgc_sale_price': self._sgc_contract_value(contract, 'sale_price', 0.0),
            'sgc_currency_id': (
                contract.currency_id.id
                if 'currency_id' in contract._fields and contract.currency_id
                else self.env.company.currency_id.id
            ),
        })
        return data

    def _sgc_unit(self):
        """The unit this record is for."""
        if 'manual_property_id' in self._fields:
            return self.manual_property_id
        return self.env['property.details'].browse()

    def _sgc_load_contract(self):
        """Resolve the contract for the unit and return the data to apply."""
        resolver = self.env['sgc.contract.resolver']
        unit = self._sgc_unit()
        contract = resolver.resolve_for_unit(unit)
        return self._sgc_pull_contract_data(contract)

    def _sgc_apply_contract_data(self, data):
        """Write the pulled data onto the record, without overwriting the
        fields the user has already filled in by hand."""
        if not data:
            return
        values = {}
        for field_name, value in data.items():
            if field_name not in self._fields:
                continue
            field = self._fields[field_name]
            if field.type == 'many2one':
                if value and not self[field_name]:
                    values[field_name] = value
            elif field.type == 'monetary':
                if value and not self[field_name]:
                    values[field_name] = value
            else:
                if value and not self[field_name]:
                    values[field_name] = value
        if values:
            self.write(values)

    # ------------------------------------------------------------------
    # Onchanges
    # ------------------------------------------------------------------
    @api.onchange('manual_property_id')
    def _onchange_manual_property_id_sgc_contract(self):
        """Choosing the unit resolves the contract and suggests its details."""
        for record in self:
            record._sgc_apply_contract_data(record._sgc_load_contract())

    @api.onchange('sgc_sale_contract_id')
    def _onchange_sgc_sale_contract_id(self):
        """Re-pull the details when the contract is changed by hand."""
        for record in self:
            if not record.sgc_sale_contract_id:
                continue
            data = record._sgc_pull_contract_data(record.sgc_sale_contract_id)
            values = {
                key: value for key, value in data.items()
                if key in record._fields and value
            }
            if values:
                record.update(values)

    # ------------------------------------------------------------------
    # Action
    # ------------------------------------------------------------------
    def action_load_from_contract(self):
        """Refresh the contract details from the unit."""
        for record in self:
            data = record._sgc_load_contract()
            if not data:
                continue
            values = {key: value for key, value in data.items() if key in record._fields and value}
            if values:
                record.write(values)
        return True
