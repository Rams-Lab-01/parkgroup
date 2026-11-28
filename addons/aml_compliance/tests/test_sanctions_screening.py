# -*- coding: utf-8 -*-
"""Regression tests for OpenSanctions match screening.

Covers the production RPC_ERROR on res.partner action_run_sanctions_screening:

    AttributeError: 'str' object has no attribute 'get'
      at sanctions_screening.py, in screen_partner
        score_pct = round(hit.get('score', 0) * 100, 1)

The /match endpoint returns responses.<query> as an OBJECT
({status, results, total, query}), not as the hit list. Returning that object
made screen_partner iterate its KEYS -- strings -- hence the AttributeError.
"""

from unittest.mock import patch

from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger


class TestOpenSanctionsMatchUnwrap(TransactionCase):
    """match_partner must unwrap responses.partner.results into a hit list."""

    @staticmethod
    def _payload(per_query):
        return {'responses': {'partner': per_query}, 'limit': 5}

    def _match(self, payload):
        config = self.env['aml.opensanctions.config'].get_config() or \
            self.env['aml.opensanctions.config'].create({
                'name': 'Test OS Config',
                'api_url': 'https://api.opensanctions.org',
                'dataset': 'default',
                'active': True,
            })
        partner = self.env['res.partner'].create({'name': 'Test Person'})
        with patch('requests.post') as post:
            post.return_value.status_code = 200
            post.return_value.raise_for_status.return_value = None
            post.return_value.json.return_value = payload
            hits = config.match_partner(partner)
        return hits

    @mute_logger('odoo.addons.aml_compliance.models.opensanctions_config')
    def test_object_payload_unwrapped_to_results_list(self):
        """The exact shape that crashed: per-query is an object."""
        hit = {'caption': 'John Smith', 'score': 1.0, 'match': True,
               'id': 'kprusi-1', 'datasets': ['kp_rusi_reports'],
               'schema': 'Person'}
        payload = self._payload({
            'status': 200,
            'results': [hit],
            'total': {'value': 1, 'relation': 'eq'},
            'query': {'schema': 'Person', 'properties': {'name': ['Test Person']}},
        })
        hits = self._match(payload)
        self.assertIsInstance(hits, list)
        self.assertEqual(len(hits), 1)
        self.assertIsInstance(hits[0], dict)
        self.assertEqual(hits[0]['caption'], 'John Smith')
        self.assertEqual(hits[0]['score'], 1.0)

    @mute_logger('odoo.addons.aml_compliance.models.opensanctions_config')
    def test_non_matching_candidates_filtered(self):
        """Only hits above threshold (match=true) are returned."""
        payload = self._payload({'status': 200, 'results': [
            {'caption': 'Real Hit', 'score': 0.95, 'match': True, 'id': 'a'},
            {'caption': 'Loose Candidate', 'score': 0.21, 'match': False, 'id': 'b'},
        ], 'total': {'value': 2, 'relation': 'eq'}, 'query': {}})
        hits = self._match(payload)
        self.assertEqual([h['caption'] for h in hits], ['Real Hit'])

    @mute_logger('odoo.addons.aml_compliance.models.opensanctions_config')
    def test_empty_and_malformed_payloads_yield_empty_list(self):
        """Never raise on a malformed provider payload."""
        self.assertEqual(self._match(self._payload({'status': 200, 'results': []})), [])
        self.assertEqual(self._match(self._payload(None)), [])
        self.assertEqual(self._match({'responses': {}}), [])
        self.assertEqual(self._match({}), [])
        self.assertEqual(self._match(self._payload('garbage')), [])

    @mute_logger('odoo.addons.aml_compliance.models.opensanctions_config')
    def test_bare_list_payload_tolerated(self):
        """A proxy returning the hit list directly still works."""
        payload = self._payload([{'caption': 'X', 'score': 0.9, 'match': True, 'id': 'x'}])
        hits = self._match(payload)
        self.assertEqual(len(hits), 1)


class TestScreenPartnerHitShape(TransactionCase):
    """screen_partner must survive malformed entries without an RPC error."""

    @mute_logger('odoo.addons.aml_compliance.models.opensanctions_config')
    def test_malformed_hit_is_skipped_not_raised(self):
        partner = self.env['res.partner'].create({'name': 'Malformed Hit Test'})
        with patch.object(
            type(self.env['aml.opensanctions.config']),
            'match_partner',
            lambda self, p: ['not-a-dict', 42, {'caption': 'Good', 'score': 0.9}],
        ):
            results = self.env['aml.screening.result'].screen_partner(partner)
        self.assertTrue(results)
        self.assertEqual(results.mapped('matched_name'), ['Good'])

    @mute_logger('odoo.addons.aml_compliance.models.opensanctions_config')
    def test_same_name_different_entity_does_not_violate_unique(self):
        """Two same-named hits from different entity ids must not collide on
        UNIQUE(listed_name, list_source)."""
        partner = self.env['res.partner'].create({'name': 'Duplicate Name Test'})
        hits = [
            {'caption': 'Same Name', 'score': 1.0, 'match': True,
             'id': 'entity-aaa', 'datasets': ['kp_rusi_reports'], 'schema': 'Person'},
            {'caption': 'Same Name', 'score': 1.0, 'match': True,
             'id': 'entity-bbb', 'datasets': ['kp_rusi_reports'], 'schema': 'Person'},
        ]
        with patch.object(
            type(self.env['aml.opensanctions.config']), 'match_partner',
            lambda self, p: hits,
        ):
            results = self.env['aml.screening.result'].screen_partner(partner)
        self.assertTrue(results)
        sources = results.mapped('sanctions_entry_id.list_source')
        self.assertTrue(sources)
        self.assertNotIn('custom', sources)


class TestBatchScreeningDisabled(TransactionCase):
    """Existing customers must not be auto-screened."""

    def test_batch_screening_cron_is_inactive(self):
        cron = self.env.ref('aml_compliance.cron_batch_screening', raise_if_not_found=False)
        if cron:
            self.assertFalse(
                cron.active,
                "Batch sanctions screening must stay inactive: screening the "
                "existing customer base is an explicit operator action.",
            )

    def test_existing_partners_not_auto_screened_on_write(self):
        """Saving a partner must not silently trigger a sanctions API call."""
        partner = self.env['res.partner'].create({'name': 'No Auto Screen Test'})
        before = self.env['aml.screening.result'].search_count(
            [('partner_id', '=', partner.id)])
        partner.write({'phone': '+65 6000 0000'})
        after = self.env['aml.screening.result'].search_count(
            [('partner_id', '=', partner.id)])
        self.assertEqual(before, after)
