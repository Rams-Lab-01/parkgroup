from odoo.addons.account.tests.common import AccountTestInvoicingCommon
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged


@tagged('post_install', '-at_install')
class TestUnitLink(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.user.group_ids += cls.env.ref('sgc_escrow.group_escrow_user')  # picking a unit needs read access to units
        cls.project = cls.env['property.project'].sudo().create(
            {'name': 'UL Project', 'code': 'ULP', 'company_id': cls.env.company.id})
        # a second project with the SAME unit number: the pair, not the number,
        # is what identifies a unit
        cls.project_second = cls.env['property.project'].sudo().create(
            {'name': 'UL Project 2', 'code': 'UL2', 'company_id': cls.env.company.id})
        cls.unit_a, cls.unit_b, cls.unit_c = (cls.env['property.details'].sudo().create({
            'name': 'UL Unit %s' % n, 'unit_number': n, 'project_id': cls.project.id,
            'sale_price': 1000000.0, 'company_id': cls.env.company.id}) for n in ('A1', 'B1', 'C1'))
        cls.twin_a1 = cls.env['property.details'].sudo().create({
            'name': 'UL2 Unit A1', 'unit_number': 'A1', 'project_id': cls.project_second.id,
            'sale_price': 1000000.0, 'company_id': cls.env.company.id})

    def _paid_invoice(self):
        invoice = self.init_invoice('out_invoice', amounts=[1000.0], post=True)
        payment = self.env['account.payment.register'].with_context(
            active_model='account.move', active_ids=invoice.ids).create({'amount': 1000.0})._create_payments()
        return invoice, payment

    def _wizard(self, records, unit, project=None):
        return self.env['unit.link.wizard'].with_context(
            active_model=records._name, active_ids=records.ids).create({
                'project_id': (project or unit.project_id).id,
                'property_id': unit.id})

    def test_link_invoice_and_payment_then_clear(self):
        invoice, payment = self._paid_invoice()
        self.assertFalse(invoice.property_id)
        self.assertFalse(payment.property_id)
        self.assertTrue(invoice.manual_link_ready)
        self.assertTrue(payment.manual_link_ready)

        wiz = self._wizard(invoice, self.unit_a)
        self.assertEqual(wiz.invoice_ids, invoice)  # preloaded from the list selection
        wiz.action_link()
        self.assertEqual(invoice.property_id, self.unit_a)
        self.assertEqual(invoice.manual_project_id, self.project)
        # the payment derives its unit from the invoice it settles ...
        self.assertEqual(payment.property_id, self.unit_a)
        # ... so a manual link there is now refused: it is already attributed
        with self.assertRaises(UserError):
            self._wizard(payment, self.unit_b).action_link()
        with self.assertRaises(ValidationError):
            payment.manual_property_id = self.unit_b

        self._wizard(payment, self.unit_b).action_unlink()
        self.assertEqual(payment.property_id, self.unit_a)  # derived again from the invoice
        self._wizard(invoice, self.unit_a).action_unlink()
        self.assertFalse(invoice.property_id)
        self.assertFalse(invoice.manual_property_id)

    def test_clearing_a_standalone_payment_link_removes_the_attribution(self):
        """A receipt that settles nothing must lose its unit when the manual link
        is cleared.

        The payment attribution compute used to assign only on a match, so the
        previous unit stayed on the record once nothing attributed it any more:
        finance clear a wrong link and the payment kept showing the unit.
        """
        payment = self.env['account.payment'].create({
            'payment_type': 'inbound',
            'partner_type': 'customer',
            'partner_id': self.partner_a.id,
            'amount': 500.0,
            'journal_id': self.company_data['default_journal_bank'].id,
        })
        payment.action_post()
        self.assertEqual(payment.state, 'in_process')
        self.assertFalse(payment.property_id)
        self.assertTrue(payment.manual_link_ready)

        self._wizard(payment, self.unit_a).action_link()
        self.assertEqual(payment.manual_property_id, self.unit_a)
        self.assertEqual(payment.property_id, self.unit_a)
        self.assertEqual(payment.project_id, self.project)
        self.assertEqual(payment.property_unit_no, 'A1')

        # the UI path a wrong link is corrected with
        self._wizard(payment, self.unit_a).action_unlink()
        self.assertFalse(payment.manual_property_id)
        self.assertFalse(payment.property_id, 'the unit must not outlive the manual link')
        self.assertFalse(payment.project_id)
        self.assertFalse(payment.property_unit_no)

    def test_manual_unit_is_fallback_only_over_contract(self):
        """A contract-backed invoice must be fixed through the contract, not overridden."""
        buyer = self.env['res.partner'].create({'name': 'UL Buyer'})
        contract = self.env['sale.contract'].sudo().create({
            'name': 'UL Contract', 'property_id': self.unit_a.id, 'buyer_id': buyer.id,
            'sale_price': 1000000.0, 'company_id': self.env.company.id})
        invoice = self.init_invoice('out_invoice', partner=buyer, amounts=[500.0], post=True)
        invoice.sold_id = contract
        self.assertEqual(invoice.property_id, self.unit_a)
        self.assertFalse(invoice.manual_link_ready)
        # the wizard refuses ...
        with self.assertRaises(UserError):
            self._wizard(invoice, self.unit_b).action_link()
        with self.assertRaises(UserError):
            self._wizard(invoice, self.unit_a).action_link()
        # ... and so does a direct field write (both models' guard)
        with self.assertRaises(ValidationError):
            invoice.manual_property_id = self.unit_b

    def test_wizard_needs_project_then_unit(self):
        inv = self.init_invoice('out_invoice', amounts=[100.0], post=True)
        wiz = self.env['unit.link.wizard'].with_context(
            active_model='account.move', active_ids=inv.ids).create({})
        wiz.invoice_ids = [(6, 0, inv.ids)]
        with self.assertRaises(UserError):
            wiz.action_link()  # project first: a unit number alone is not unique
        wiz.project_id = self.project
        with self.assertRaises(UserError):
            wiz.action_link()  # no unit picked yet

    def test_wizard_rejects_unit_of_another_project(self):
        """Project + Unit is one decision: the unit must belong to the picked project."""
        inv = self.init_invoice('out_invoice', amounts=[100.0], post=True)
        wiz = self.env['unit.link.wizard'].with_context(
            active_model='account.move', active_ids=inv.ids).create({})
        wiz.invoice_ids = [(6, 0, inv.ids)]
        wiz.project_id = self.project_second
        wiz.property_id = self.unit_a  # API-level bypass of the UI domain
        with self.assertRaises(UserError):
            wiz.action_link()  # UL Unit A1 belongs to UL Project, not UL Project 2
        self.assertFalse(inv.property_id)

    def test_wizard_from_unit_form_carries_its_project(self):
        wiz = self.env['unit.link.wizard'].with_context(
            active_model='property.details', active_ids=self.unit_a.ids).create({})
        self.assertEqual(wiz.project_id, self.project)   # the pair is preloaded together
        self.assertEqual(wiz.property_id, self.unit_a)
        with self.assertRaises(UserError):
            wiz.action_link()  # nothing picked
        wiz.invoice_ids = self.init_invoice('out_invoice', amounts=[100.0], post=True)
        wiz.property_id = False
        with self.assertRaises(UserError):
            wiz.action_link()  # no unit picked

    def test_manual_link_survives_recompute_and_contract_change(self):
        """A link set while detection failed stays until cleared, contract or not."""
        buyer = self.env['res.partner'].create({'name': 'UL Buyer 2'})
        c1, c2 = (self.env['sale.contract'].sudo().create({
            'name': name, 'property_id': unit.id, 'buyer_id': buyer.id,
            'sale_price': 1000000.0, 'company_id': self.env.company.id})
            for name, unit in (('UL C1', self.unit_a), ('UL C2', self.unit_c)))
        invoice = self.init_invoice('out_invoice', partner=buyer, amounts=[500.0], post=True)
        invoice.manual_property_id = self.unit_b  # no contract yet: allowed
        self.assertEqual(invoice.property_id, self.unit_b)
        invoice._compute_property_unit_links()  # what the offplan upgrade hook runs on every invoice
        self.assertEqual(invoice.property_id, self.unit_b)
        invoice.sold_id = c1  # the contract appears later; the standing choice persists
        self.assertEqual(invoice.property_id, self.unit_b)
        self.assertFalse(invoice.manual_link_ready)  # but no further manual edits
        invoice.manual_property_id = False
        self.assertEqual(invoice.property_id, self.unit_a)  # back to the unit of the contract

    def test_payment_manual_is_fallback_only_over_invoices(self):
        invoice, payment = self._paid_invoice()
        invoice.manual_property_id = self.unit_a
        self.assertEqual(payment.property_id, self.unit_a)
        self.assertFalse(payment.manual_link_ready)
        # drop the reconcile: no invoice attribution left, the link is allowed
        # again. The refused write above poisoned the ORM cache (a failed
        # constrains leaves the value assigned), so unwind it with a savepoint
        # before interacting with the payment again.
        with self.assertRaises(ValidationError):
            with self.env.cr.savepoint():
                payment.manual_property_id = self.unit_b
        self.env.invalidate_all()  # refused writes leave the in-memory cache dirty
        receivable = invoice.line_ids.filtered(lambda line: line.account_id.account_type == 'asset_receivable')
        counter = receivable.matched_credit_ids.credit_move_id
        receivable.remove_move_reconcile()
        self.assertTrue(payment.manual_link_ready)
        payment.manual_property_id = self.unit_b  # standby choice for the receipt
        (receivable | counter).reconcile()
        self.assertEqual(payment.property_id, self.unit_b)  # its own link is never lost

    def test_payment_refusal_names_the_invoice_and_the_unit(self):
        """The refusal must point at the record to fix: the invoice, not the payment."""
        invoice, payment = self._paid_invoice()
        invoice.manual_property_id = self.unit_a
        with self.assertRaises(ValidationError) as caught:
            with self.env.cr.savepoint():
                payment.manual_property_id = self.unit_b
        message = str(caught.exception)
        self.assertIn(invoice.display_name, message)  # the invoice to fix is named
        self.assertIn(self.unit_a.display_name, message)  # and the unit it carries
        self.assertNotIn('Clear the manual link on that invoice', message)

    def test_wizard_blocks_a_payment_whose_invoice_carries_a_unit(self):
        """The wizard guard and the constraint must agree on what is blocked."""
        invoice, payment = self._paid_invoice()
        invoice.manual_property_id = self.unit_a
        wizard = self._wizard(payment, self.unit_b)
        with self.assertRaises(UserError) as caught:
            with self.env.cr.savepoint():
                wizard.action_link()
        self.assertIn(payment.display_name, str(caught.exception))

    def test_credit_note_and_duplicate_keep_the_link(self):
        invoice = self.init_invoice('out_invoice', amounts=[300.0], post=True)
        invoice.manual_property_id = self.unit_b
        credit_note = invoice._reverse_moves([{'ref': 'UL reversal'}])
        self.assertEqual(credit_note.property_id, self.unit_b)
        self.assertEqual(invoice.copy().property_id, self.unit_b)

    def test_same_unit_number_in_two_projects_is_two_units(self):
        """The model finds the project unit, not the first unit with that number."""
        buyer = self.env['res.partner'].create({'name': 'UL Buyer 3'})
        contract = self.env['sale.contract'].sudo().create({
            'name': 'UL Contract T', 'property_id': self.twin_a1.id, 'buyer_id': buyer.id,
            'sale_price': 1000000.0, 'company_id': self.env.company.id})
        invoice = self.init_invoice('out_invoice', partner=buyer, amounts=[500.0], post=True)
        invoice.sold_id = contract
        self.assertEqual(invoice.property_id, self.twin_a1)
        self.assertEqual(invoice.project_id, self.project_second)
