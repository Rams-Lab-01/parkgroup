"""PGRE Sync applier: CRM opportunities, sale contracts and property inventory.

pgre keeps the sale pipeline in ``crm.lead`` (not in a ``sale.contract``
model): an opportunity carries the unit (``property_id``), the price
(``expected_revenue``) and the payment plan (``payment_plan_id``). Once that
opportunity reaches the SPA stage it is a sale contract on the local side.

This mixin mirrors three things from that source:

* the opportunity itself, into the local CRM (create / update / archive);
* a local ``sale.contract`` for every active SPA/Oqood opportunity, adopting
  the contract the migration already loaded when one exists on the same unit;
* the unit's inventory state, without ever releasing a unit that still has an
  active local contract (the local contract, not a stale remote flag, wins).

The unit applier runs after the CRM applier (see ``specs.WATCHED``) so a
contract created from an SPA opportunity is already visible when the unit is
reconciled.
"""

import logging

from odoo import fields
from odoo.exceptions import UserError
from odoo.tools import html2plaintext

from . import specs
from .applier_base import m2o, norm_key, norm_name, source_write_date_str

_logger = logging.getLogger(__name__)


class CrmMixin:
    """CRM opportunity / sale contract / unit inventory paths."""

    # ------------------------------------------------------------------
    # crm.lead
    # ------------------------------------------------------------------
    def apply_lead(self, record, binding):
        pgre_id = record.get('id')
        Lead = self.env['crm.lead'].sudo().with_context(active_test=False)

        lead = Lead.browse()
        if binding:
            lead = Lead.browse(binding.vps_id)
            if not lead.exists():
                self._log('info', 'Binding crm.lead #%s points at a missing local '
                          'record; treating the source as new.' % pgre_id,
                          model='crm.lead', pgre_id=pgre_id)
                if not self.dry_run:
                    binding.unlink()
                binding = None
                lead = Lead.browse()

        unit = (self.resolve_unit(record.get('property_id'))
                if record.get('property_id') else self.env['property.details'].browse())
        partner = (self.resolve_partner(record.get('partner_id'))
                   if record.get('partner_id') else self.env['res.partner'].browse())
        if not partner and lead.partner_id:
            partner = lead.partner_id

        if not lead:
            lead = self._match_lead(record, unit, partner)

        vals = self.lead_vals(record, unit, partner)
        if not lead:
            # Archived opportunities that never existed locally are history, not
            # CRM work: do not backfill hundreds of dead leads. An archived lead
            # that *is* bound locally still gets updated below.
            if not record.get('active', True):
                self._log('skip', 'Archived PGRE opportunity #%s (%s) has no local '
                          'match; not creating a dead CRM record.'
                          % (pgre_id, record.get('name')),
                          model='crm.lead', pgre_id=pgre_id)
                return 'skipped'
            if self.dry_run:
                self._log('create', 'Would create crm.lead from PGRE opportunity #%s '
                          '(%s, unit %s, %s).'
                          % (pgre_id, record.get('name'), unit.name or '-',
                             record.get('expected_revenue')),
                          model='crm.lead', pgre_id=pgre_id, payload=record)
                self._ensure_contract(record, unit, partner, lead=None)
                return 'created'
            lead = Lead.create(vals)
            self.binding_model.bind('crm.lead', pgre_id, lead.id,
                                    source_write_date_str(record))
            self._log('create', 'Created crm.lead %s from PGRE opportunity #%s '
                      '(%s, unit %s).' % (lead.id, pgre_id, lead.name,
                                          unit.name or '-'),
                      model='crm.lead', pgre_id=pgre_id, vps_id=lead.id)
            outcome = 'created'
        else:
            self._claimed_leads.add(lead.id)
            if self.dry_run:
                changed = self.changed_fields(lead, vals)
                if changed:
                    self._log('write', 'Would update crm.lead %s (pgre #%s): %s'
                              % (lead.id, pgre_id, ', '.join(changed)),
                              model='crm.lead', pgre_id=pgre_id, vps_id=lead.id)
                    outcome = 'updated'
                else:
                    self._log('skip', 'crm.lead %s (pgre #%s) already in sync.'
                              % (lead.id, pgre_id),
                              model='crm.lead', pgre_id=pgre_id, vps_id=lead.id)
                    outcome = 'skipped'
            else:
                changed = self.changed_fields(lead, vals)
                if changed:
                    lead.write({key: vals[key] for key in changed})
                    self._log('write', 'Updated crm.lead %s (pgre #%s): %s'
                              % (lead.id, pgre_id, ', '.join(changed)),
                              model='crm.lead', pgre_id=pgre_id, vps_id=lead.id)
                    outcome = 'updated'
                else:
                    self._log('skip', 'crm.lead %s (pgre #%s) already in sync.'
                              % (lead.id, pgre_id),
                              model='crm.lead', pgre_id=pgre_id, vps_id=lead.id)
                    outcome = 'skipped'
                self.binding_model.bind('crm.lead', pgre_id, lead.id,
                                        source_write_date_str(record))

        if record.get('active', True) and unit:
            self._ensure_contract(record, unit, partner, lead)
        return outcome

    def lead_vals(self, record, unit, partner):
        """Local crm.lead values for one pgre opportunity.

        Descriptive fields are only written when the source has a value: the
        local CRM often carries a better address than pgre's empty one, and a
        sync must not blank it.
        """
        stage = self._local_stage(record.get('stage_id'))
        amount = float(record.get('expected_revenue') or 0.0)
        company = (unit.company_id or self.resolve_company(record.get('company_id')))
        probability = self._lead_probability(record, stage)
        vals = {
            'name': record.get('name') or (partner.name if partner else '') or
                    ('PGRE #%s' % record.get('id')),
            'type': 'opportunity' if unit else (record.get('type') or 'lead'),
            'partner_id': partner.id if partner else False,
            'stage_id': stage.id if stage else False,
            'property_id': unit.id if unit else False,
            'expected_revenue': amount,
            'probability': probability,
            'company_id': company.id,
            'active': bool(record.get('active', True)),
        }
        optional = {
            'partner_name': record.get('partner_name') or (partner.name if partner else ''),
            'contact_name': record.get('contact_name'),
            'email_from': record.get('email_from') or (partner.email if partner else ''),
            'phone': record.get('phone') or (partner.phone if partner else ''),
            'mobile': record.get('mobile'),
            'function': record.get('function'),
            'title': record.get('title'),
            'street': record.get('street'),
            'street2': record.get('street2'),
            'city': record.get('city'),
            'zip': record.get('zip'),
            'website': record.get('website'),
            'date_deadline': record.get('date_deadline'),
        }
        Lead = self.env['crm.lead']
        for key, value in optional.items():
            if key in Lead._fields and value:
                vals[key] = value
        return vals

    def _lead_probability(self, record, stage):
        if stage and stage.is_won:
            return 100.0
        raw = float(record.get('probability') or 0.0)
        # pgre stores 0.06 for 6 % on some stages and 6.0 on others.
        return round(raw * 100.0, 2) if 0.0 < raw <= 1.0 else round(raw, 2)

    def _local_stage(self, value):
        name = value[1] if isinstance(value, (list, tuple)) and len(value) > 1 else ''
        target = specs.CRM_STAGE_MAP.get(norm_key(name))
        Stage = self.env['crm.stage']
        if target:
            stage = Stage.search([('name', '=', target)], limit=1)
            if stage:
                return stage
        return Stage.search([], order='sequence', limit=1)

    def _match_lead(self, record, unit, partner):
        """Find the local lead this source opportunity already is.

        The strongest keys are the unit + customer; pgre names a property
        opportunity after the unit number ('416'), and the customer can hold
        several units, so the name is used together with e-mail/partner rather
        than on its own.
        """
        Lead = self.env['crm.lead'].sudo().with_context(active_test=False)
        pgre_id = record.get('id')
        name = record.get('name') or ''
        email = (record.get('email_from') or '').strip()
        phone = (record.get('phone') or '').strip()

        def available(lead):
            return self._lead_available(lead, pgre_id)

        def pick(domain):
            return Lead.search(domain, limit=10).filtered(available)

        if unit:
            candidates = pick([('property_id', '=', unit.id)] +
                              ([('partner_id', '=', partner.id)] if partner else []))
            if len(candidates) == 1:
                return candidates
            exact = candidates.filtered(
                lambda l: norm_name(l.name) == norm_name(name)) if name else candidates.browse()
            if len(exact) == 1:
                return exact

        domains = []
        if email and name:
            domains.append([('email_from', '=ilike', email), ('name', '=ilike', name)])
        if partner and name:
            domains.append([('partner_id', '=', partner.id), ('name', '=ilike', name)])
        if email:
            domains.append([('email_from', '=ilike', email)])
        if phone and name:
            domains.append([('phone', 'ilike', phone), ('name', '=ilike', name)])
        for domain in domains:
            candidates = pick(domain)
            if len(candidates) == 1:
                return candidates
            exact = candidates.filtered(
                lambda l: norm_name(l.name) == norm_name(name)) if name else candidates.browse()
            if len(exact) == 1:
                return exact
        return Lead.browse()

    def _lead_available(self, lead, pgre_id):
        if lead.id in self._claimed_leads:
            return False
        binding = self.binding_model.for_vps('crm.lead', lead.id)
        return not binding or binding.pgre_id == pgre_id

    # ------------------------------------------------------------------
    # sale.contract (derived from an SPA/Oqood opportunity)
    # ------------------------------------------------------------------
    def _ensure_contract(self, record, unit, partner, lead):
        stage_name = (record.get('stage_id')[1]
                      if isinstance(record.get('stage_id'), (list, tuple)) and
                      len(record.get('stage_id')) > 1 else '')
        target_state = specs.CONTRACT_STAGE_MAP.get(norm_key(stage_name))
        if not target_state or not unit:
            return
        partner = partner or (lead.partner_id if lead else self.env['res.partner'].browse())
        if not partner:
            self._log('conflict', 'PGRE opportunity #%s is in %s but has no customer; '
                      'cannot create a sale contract.' % (record.get('id'), stage_name),
                      model='crm.lead', pgre_id=record.get('id'))
            return

        pgre_id = record.get('id')
        Contract = self.env['sale.contract'].sudo()
        binding = self.binding_model.get_binding('sale.contract', pgre_id)
        contract = Contract.browse(binding.vps_id) if binding else Contract.browse()
        if binding and not contract.exists():
            self._log('info', 'Binding sale.contract #%s points at a missing local '
                      'record; treating the source as new.' % pgre_id,
                      model='sale.contract', pgre_id=pgre_id)
            if not self.dry_run:
                binding.unlink()
            binding = None
            contract = Contract.browse()

        if not contract:
            contract = self._find_contract(record, unit, partner)

        amount = float(record.get('expected_revenue') or 0.0)
        if contract:
            self._update_contract(record, contract, lead, partner, target_state, amount)
        else:
            self._create_contract(record, unit, partner, lead, target_state, amount)
        self._set_unit_state(unit, 'sold',
                             'opportunity #%s is in %s' % (pgre_id, stage_name))

    def _find_contract(self, record, unit, partner):
        """Adopt the local contract the migration already loaded for this unit.

        The bulk import created 223 contracts without a lead link. Matching by
        unit is safe because an active SPA opportunity owns exactly one unit,
        and only one non-cancelled contract exists on it; the customer name is
        still preferred when several rows exist.
        """
        Contract = self.env['sale.contract'].sudo()
        candidates = Contract.search([
            ('property_id', '=', unit.id),
            ('state', 'not in', list(specs.CONTRACT_CLOSED_STATES)),
        ])
        candidates = candidates.filtered(
            lambda c: c.id not in self._claimed_contracts and
            self._contract_available(c, record.get('id')))
        exact = candidates.filtered(
            lambda c: c.buyer_id == partner or
            norm_name(c.buyer_id.name) == norm_name(partner.name))
        if len(exact) == 1:
            return exact
        if len(candidates) == 1:
            return candidates
        same_price = candidates.filtered(
            lambda c: abs((c.sale_price or 0.0) -
                          float(record.get('expected_revenue') or 0.0)) < 0.01)
        if len(same_price) == 1:
            return same_price
        if candidates:
            self._log('conflict', 'PGRE opportunity #%s matches %s contracts on %s; '
                      'refusing to guess which one is the mirror.'
                      % (record.get('id'), len(candidates), unit.name),
                      model='sale.contract', pgre_id=record.get('id'))
        return Contract.browse()

    def _contract_available(self, contract, pgre_id):
        binding = self.binding_model.for_vps('sale.contract', contract.id)
        return not binding or binding.pgre_id == pgre_id

    def _update_contract(self, record, contract, lead, partner, target_state, amount):
        pgre_id = record.get('id')
        self._claimed_contracts.add(contract.id)
        vals = {}
        if lead and 'lead_id' in contract._fields and not contract.lead_id:
            vals['lead_id'] = lead.id
        contact = {
            'buyer_name': partner.name,
            'buyer_email': record.get('email_from') or partner.email,
            'buyer_mobile': record.get('phone') or partner.phone,
        }
        for key, value in contact.items():
            if key in contract._fields and not contract[key] and value:
                vals[key] = value
        if not contract.sale_price and amount:
            vals['sale_price'] = amount
        current_rank = specs.CONTRACT_STATE_RANK.get(contract.state, -1)
        target_rank = specs.CONTRACT_STATE_RANK.get(target_state, -1)
        if target_rank > current_rank and contract.state not in specs.CONTRACT_CLOSED_STATES:
            vals['state'] = target_state
        if self.dry_run:
            if vals:
                self._log('write', 'Would link/advance sale.contract %s (pgre #%s): %s'
                          % (contract.name, pgre_id, ', '.join(sorted(vals))),
                          model='sale.contract', pgre_id=pgre_id, vps_id=contract.id)
            else:
                self._log('skip', 'sale.contract %s (pgre #%s) already mirrors the '
                          'opportunity.' % (contract.name, pgre_id),
                          model='sale.contract', pgre_id=pgre_id, vps_id=contract.id)
            return
        if vals:
            contract.write(vals)
            self._log('write', 'Linked sale.contract %s to opportunity #%s: %s'
                      % (contract.name, pgre_id, ', '.join(sorted(vals))),
                      model='sale.contract', pgre_id=pgre_id, vps_id=contract.id)
        else:
            self._log('skip', 'sale.contract %s (pgre #%s) already mirrors the '
                      'opportunity.' % (contract.name, pgre_id),
                      model='sale.contract', pgre_id=pgre_id, vps_id=contract.id)
        self.binding_model.bind('sale.contract', pgre_id, contract.id,
                                source_write_date_str(record))

    def _create_contract(self, record, unit, partner, lead, target_state, amount):
        pgre_id = record.get('id')
        company = unit.company_id or self.resolve_company(record.get('company_id'))
        schedule = self._schedule_for_term(record.get('payment_plan_id'), company)
        contract_date = self._contract_date(record)
        vals = {
            'name': self._next_contract_name(),
            'property_id': unit.id,
            'buyer_id': partner.id,
            'sale_price': amount,
            'currency_id': company.currency_id.id,
            'company_id': company.id,
            'contract_date': contract_date,
            'state': target_state,
            'notes': 'Synced from PGRE opportunity #%s (%s).'
                     % (pgre_id, record.get('name') or ''),
        }
        if lead and 'lead_id' in self.env['sale.contract']._fields:
            vals['lead_id'] = lead.id
        if schedule:
            vals['payment_schedule_id'] = schedule.id
        for key, value in {
            'buyer_name': partner.name,
            'buyer_email': record.get('email_from') or partner.email,
            'buyer_mobile': record.get('phone') or partner.phone,
        }.items():
            if value and key in self.env['sale.contract']._fields:
                vals[key] = value
        if self.dry_run:
            self._log('create', 'Would create sale.contract from PGRE opportunity #%s '
                      '(%s, %s, %s, %s).'
                      % (pgre_id, partner.name, unit.name, amount, target_state),
                      model='sale.contract', pgre_id=pgre_id, payload=record)
            return
        contract = self.env['sale.contract'].sudo().create(vals)
        self._claimed_contracts.add(contract.id)
        self.binding_model.bind('sale.contract', pgre_id, contract.id,
                                source_write_date_str(record))
        self._log('create', 'Created sale.contract %s from PGRE opportunity #%s '
                  '(%s, %s, %s).'
                  % (contract.name, pgre_id, partner.name, unit.name, target_state),
                  model='sale.contract', pgre_id=pgre_id, vps_id=contract.id)
        if schedule:
            try:
                with self.env.cr.savepoint():
                    contract.action_generate_installments()
            except Exception as exc:  # noqa: BLE001 - the contract itself is valid
                _logger.warning('Installment generation failed for %s: %s',
                                contract.name, exc)
                self._log('conflict', 'Contract %s was created but its installments '
                          'could not be generated: %s' % (contract.name, exc),
                          model='sale.contract', pgre_id=pgre_id, vps_id=contract.id)

    def _contract_date(self, record):
        for key in ('date_last_stage_update', 'create_date'):
            value = record.get(key)
            if value:
                return str(value)[:10]
        return fields.Date.context_today(self.env['sale.contract'])

    def _next_contract_name(self):
        """Next free SC/<year>/NNNNN reference.

        The migration loaded contracts with explicit references without
        advancing the ir.sequence, so next_by_code currently returns a number
        that is already in use. Scanning the existing references keeps the
        normal format and never creates two contracts with the same name.
        """
        Contract = self.env['sale.contract'].sudo()
        year = fields.Date.context_today(Contract).year
        prefix = 'SC/%s/' % year
        names = Contract.search([('name', '=like', prefix + '%')]).mapped('name')
        numbers = []
        for name in names:
            suffix = str(name)[len(prefix):]
            if suffix.isdigit():
                numbers.append(int(suffix))
        return '%s%05d' % (prefix, (max(numbers) if numbers else 0) + 1)

    # ------------------------------------------------------------------
    # account.payment.term -> payment.schedule
    # ------------------------------------------------------------------
    def _schedule_for_term(self, value, company):
        term_id = m2o(value)
        Schedule = self.env['payment.schedule'].sudo()
        if not term_id:
            return Schedule.browse()
        if term_id in self._schedule_by_term:
            return self._schedule_by_term[term_id]

        binding = self.binding_model.get_binding('payment.schedule', term_id)
        schedule = Schedule.browse(binding.vps_id) if binding else Schedule.browse()
        if schedule.exists():
            self._schedule_by_term[term_id] = schedule
            return schedule
        name = value[1] if isinstance(value, (list, tuple)) and len(value) > 1 else ''
        existing = Schedule.search([
            ('name', '=', name), ('schedule_type', '=', 'sale'),
            ('company_id', '=', company.id)], limit=1) if name else Schedule.browse()
        if existing:
            self.binding_model.bind('payment.schedule', term_id, existing.id, False)
            self._schedule_by_term[term_id] = existing
            return existing

        rows = self.remote.read('account.payment.term', [term_id],
                                specs.PAYMENT_TERM_FIELDS)
        term = rows[0] if rows else {}
        line_ids = term.get('line_ids') or []
        lines = self.remote.read('account.payment.term.line', line_ids,
                                 specs.PAYMENT_TERM_LINE_FIELDS) if line_ids else []
        line_vals = []
        total = 0.0
        sequence = 10
        for index, line in enumerate(lines, start=1):
            if line.get('value') != 'percent':
                self._log('conflict', 'PGRE payment plan %r uses a fixed-amount '
                          'installment; the local schedule is percentage-only.'
                          % (term.get('name') or term_id),
                          model='payment.schedule', pgre_id=term_id)
                self._schedule_by_term[term_id] = Schedule.browse()
                return Schedule.browse()
            percentage = float(line.get('value_amount') or 0.0)
            total += percentage
            line_vals.append((0, 0, {
                'name': 'Installment %s' % index,
                'sequence': sequence,
                'percentage': percentage,
                'days_after': int(line.get('nb_days') or 0),
                'installment_frequency': 'one_time',
                'number_of_installments': 1,
            }))
            sequence += 10
        if not line_vals or abs(total - 100.0) > 0.01:
            self._log('conflict', 'PGRE payment plan %r totals %.2f%% (must be 100%%); '
                      'contract created without a schedule.'
                      % (term.get('name') or term_id, total),
                      model='payment.schedule', pgre_id=term_id)
            self._schedule_by_term[term_id] = Schedule.browse()
            return Schedule.browse()

        description = html2plaintext(term.get('note') or '') if term.get('note') else False
        if self.dry_run:
            self._log('create', 'Would create payment.schedule %r from PGRE plan #%s '
                      '(%s lines).' % (term.get('name') or term_id, term_id,
                                       len(line_vals)),
                      model='payment.schedule', pgre_id=term_id)
            return Schedule.browse()
        try:
            with self.env.cr.savepoint():
                schedule = Schedule.create({
                    'name': term.get('name') or 'PGRE Plan %s' % term_id,
                    'schedule_type': 'sale',
                    'description': description,
                    'company_id': company.id,
                    'schedule_line_ids': line_vals,
                })
        except Exception as exc:  # noqa: BLE001 - contract still has value
            _logger.warning('Payment schedule creation failed for term %s: %s',
                            term_id, exc)
            self._log('conflict', 'Could not mirror PGRE payment plan %r: %s'
                      % (term.get('name') or term_id, exc),
                      model='payment.schedule', pgre_id=term_id)
            self._schedule_by_term[term_id] = Schedule.browse()
            return Schedule.browse()
        self.binding_model.bind('payment.schedule', term_id, schedule.id,
                                source_write_date_str(term))
        self._schedule_by_term[term_id] = schedule
        self._log('create', 'Created payment.schedule %s from PGRE plan #%s (%s lines).'
                  % (schedule.name, term_id, len(line_vals)),
                  model='payment.schedule', pgre_id=term_id, vps_id=schedule.id)
        return schedule

    # ------------------------------------------------------------------
    # product.template -> property.details (inventory)
    # ------------------------------------------------------------------
    def apply_unit(self, record, binding):
        unit = self._unit_from_row(record)
        if not unit:
            project = self._project_for_row(record)
            if project:
                self._log('conflict', 'PGRE unit %r (building %r, template #%s) has '
                          'no local unit in project %r; inventory left unchanged.'
                          % (record.get('default_code') or record.get('name'),
                             record.get('building_name'), record.get('id'), project),
                          model='property.details', pgre_id=record.get('id'))
            return 'skipped'
        if binding:
            bound = self.env['property.details'].sudo().browse(binding.vps_id)
            if bound.exists():
                unit = bound
            elif not self.dry_run:
                binding.unlink()

        wanted_state = self._desired_unit_state(unit, record)
        vals = {}
        if wanted_state and wanted_state != unit.state:
            vals['state'] = wanted_state
        # Fill blanks only: pgre's net_price is 0 on several Park Beach units
        # while the local price is real, so a blind write would erase it.
        if not unit.sale_price and (record.get('net_price') or 0.0) > 0:
            vals['sale_price'] = float(record.get('net_price'))
        if not unit.area and (record.get('property_area') or 0.0) > 0:
            vals['area'] = float(record.get('property_area'))
        if not unit.bedrooms and record.get('bedrooms'):
            vals['bedrooms'] = int(record.get('bedrooms'))
        if not unit.floor and record.get('floor'):
            vals['floor'] = int(record.get('floor'))

        if not vals:
            self._log('skip', 'Unit %s (pgre #%s) already in sync (%s).'
                      % (unit.name, record.get('id'), unit.state),
                      model='property.details', pgre_id=record.get('id'),
                      vps_id=unit.id)
            return 'skipped'
        if self.dry_run:
            self._log('write', 'Would update unit %s (pgre #%s): %s'
                      % (unit.name, record.get('id'),
                         ', '.join('%s=%s' % (k, v) for k, v in sorted(vals.items()))),
                      model='property.details', pgre_id=record.get('id'),
                      vps_id=unit.id)
            return 'updated'
        # The local EOI workflow refuses to move a unit into the sale journey
        # without a posted receipt against it. pgre can say 'booked' while it
        # has no payment at all, so that gate must not abort the whole record:
        # keep the descriptive fills, leave the state for a human to resolve.
        blocked = False
        if 'state' in vals:
            state_vals = {'state': vals.pop('state')}
            try:
                with self.env.cr.savepoint():
                    unit.write(state_vals)
            except UserError as exc:
                blocked = True
                self._log('conflict', 'Unit %s kept at %s: PGRE says %s but %s'
                          % (unit.name, unit.state, record.get('state'), exc),
                          model='property.details', pgre_id=record.get('id'),
                          vps_id=unit.id)
        if vals:
            unit.write(vals)
        self.binding_model.bind('property.details', record.get('id'), unit.id,
                                source_write_date_str(record))
        if blocked and not vals:
            return 'skipped'
        self._log('write', 'Updated unit %s (pgre #%s): %s'
                  % (unit.name, record.get('id'),
                     ', '.join('%s=%s' % (k, v) for k, v in sorted(vals.items())))
                  if vals else 'Updated unit %s (pgre #%s).'
                  % (unit.name, record.get('id')),
                  model='property.details', pgre_id=record.get('id'),
                  vps_id=unit.id)
        return 'updated'

    def _unit_from_row(self, row):
        """Remote unit row -> local property.details (empty when not ours)."""
        tid = row.get('id')
        if tid in self._unit_by_template:
            return self._unit_by_template[tid]
        Unit = self.env['property.details'].sudo()
        project = self._project_for_row(row)
        number = row.get('default_code') or row.get('name')
        unit = Unit.search([('project_id.name', '=', project),
                            ('unit_number', '=', number)], limit=1) \
            if project and number else Unit.browse()
        self._unit_by_template[tid] = unit
        return unit

    def _project_for_row(self, row):
        """Local project name for a remote building (empty when not ours)."""
        return (specs.BUILDING_PROJECTS.get(norm_key(row.get('building_name')))
                or specs.COMPANY_PROJECTS.get(m2o(row.get('company_id'))))

    def _desired_unit_state(self, unit, record):
        """Inventory state implied by the local contracts, then by pgre.

        A unit with a signed local contract is sold even when pgre still says
        'reserved'; a sold unit is never released automatically (the contract
        cancellation action releases it explicitly). This prevents a stale
        remote stage from un-selling a signed contract.
        """
        Contract = self.env['sale.contract'].sudo()
        contracts = Contract.search([
            ('property_id', '=', unit.id),
            ('state', 'not in', list(specs.CONTRACT_CLOSED_STATES)),
        ])
        if contracts.filtered(lambda c: c.state in specs.CONTRACT_SIGNED_STATES):
            return 'sold'
        if contracts.filtered(lambda c: c.state in ('booked', 'confirmed')):
            return 'booked'
        if contracts.filtered(lambda c: c.state == 'eoi'):
            return 'eoi'
        if unit.state in ('sold', 'rented', 'maintenance'):
            return unit.state
        source_state = record.get('state')
        return {
            'reserved': 'booked',
            'booked': 'booked',
            'blocked': 'maintenance',
            'free': 'available',
        }.get(source_state)

    def _set_unit_state(self, unit, state, why):
        if not unit or unit.state == state:
            return False
        if self.dry_run:
            self._log('write', 'Would set unit %s to %s (%s).'
                      % (unit.name, state, why),
                      model='property.details', pgre_id=0, vps_id=unit.id)
            return False
        try:
            with self.env.cr.savepoint():
                unit.write({'state': state})
        except UserError as exc:
            # The EOI money gate: a contract can legitimately exist while the
            # unit stays put until its receipt is mirrored. Do not lose the
            # contract over the inventory flag.
            self._log('conflict', 'Unit %s kept at %s instead of %s (%s): %s'
                      % (unit.name, unit.state, state, why, exc),
                      model='property.details', pgre_id=0, vps_id=unit.id)
            return False
        self._log('write', 'Set unit %s to %s (%s).' % (unit.name, state, why),
                  model='property.details', pgre_id=0, vps_id=unit.id)
        return True
