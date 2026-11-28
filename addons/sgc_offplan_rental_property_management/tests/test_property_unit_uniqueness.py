# -*- coding: utf-8 -*-
from psycopg2 import IntegrityError
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestPropertyUnitUniqueness(TransactionCase):
    """(The Project + Unit No. pair is the identity of a unit; enforce it at the source.)"""

    def test_unit_number_is_unique_per_project(self):
        """The same unit number may repeat across projects, never inside one."""
        company = self.env.company
        project = self.env['property.project'].sudo().create(
            {'name': 'UNIQ Project', 'code': 'UNQ', 'company_id': company.id})
        second = self.env['property.project'].sudo().create(
            {'name': 'UNIQ Project 2', 'code': 'UN2', 'company_id': company.id})
        self.env['property.details'].sudo().create({
            'name': 'UNIQ Unit 101', 'unit_number': '101', 'project_id': project.id,
            'sale_price': 1000000.0, 'company_id': company.id,
        })
        # same number in a different project: fine
        self.env['property.details'].sudo().create({
            'name': 'UNIQ2 Unit 101', 'unit_number': '101', 'project_id': second.id,
            'sale_price': 1000000.0, 'company_id': company.id,
        })
        # same number in the same project: refused. On create the row is written
        # before the constrains runs, so the unique index answers first
        # (raw IntegrityError); on later edits the friendly ValidationError of
        # _check_unit_no_unique_per_project fires instead. Each refused create
        # is wrapped in a savepoint: a failed index insert poisons the ORM
        # cache and would break the reads that follow.
        with self.assertRaises(IntegrityError):
            with self.env.cr.savepoint():
                self.env['property.details'].sudo().create({
                    'name': 'UNIQ Unit 101 again', 'unit_number': '101',
                    'project_id': project.id, 'sale_price': 1000000.0, 'company_id': company.id,
                })
        self.env.invalidate_all()  # refused writes leave the in-memory cache dirty
        # case/whitespace variants of the duplicate are refused too
        with self.assertRaises(IntegrityError):
            with self.env.cr.savepoint():
                self.env['property.details'].sudo().create({
                    'name': 'UNIQ Unit 101b', 'unit_number': ' 101',
                    'project_id': project.id, 'sale_price': 1000000.0, 'company_id': company.id,
                })
        self.env.invalidate_all()  # refused writes leave the in-memory cache dirty
        # the friendly message path: a plain write renumbers an existing unit
        # into its own project's neighbour, so the constrains (not the index)
        # answers the user
        neighbour = self.env['property.details'].sudo().create({
            'name': 'UNIQ2 Unit 202', 'unit_number': '202',
            'project_id': second.id, 'sale_price': 1000000.0, 'company_id': company.id,
        })
        with self.assertRaises(ValidationError):
            neighbour.unit_number = '101'

    def test_unit_number_empty_is_untouched(self):
        """Units without a number stay allowed (the index is partial)."""
        project = self.env['property.project'].sudo().create(
            {'name': 'UNIQ Land', 'code': 'ULND'})
        self.env['property.details'].sudo().create({
            'name': 'Land parcel A', 'project_id': project.id, 'company_id': self.env.company.id,
        })
        self.env['property.details'].sudo().create({
            'name': 'Land parcel B', 'project_id': project.id, 'company_id': self.env.company.id,
        })
