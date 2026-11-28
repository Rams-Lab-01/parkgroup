from odoo.tests import TransactionCase, tagged


@tagged('post_install', '-at_install')
class TestContactFormat(TransactionCase):

    def test_email(self):
        P = self.env['res.partner']
        self.assertEqual(P.create({'name': 'A', 'email': ' John.Doe@Example.COM '}).email, 'john.doe@example.com')
        self.assertEqual(P.create({'name': 'B', 'email': 'ab c@x.com'}).email, 'abc@x.com')
        self.assertEqual(P.create({'name': 'C', 'email': 'not-an-email'}).email, 'not-an-email')  # kept, not erased

    def test_phone(self):
        P = self.env['res.partner']
        for raw, expected in [
            ("'0971501234567", '+971501234567'),  # Excel apostrophe + stray zero
            ('p:+971 50 123 4567', '+971501234567'),  # lead-form prefix
            ('971501234567', '+971501234567'),  # no +
            ('00971501234567', '+971501234567'),
            ('050-123 4567', '+971501234567'),  # local
            ('+91 98765 43210', '+919876543210'),  # other countries keep their code
            ("'0919876543210", '+919876543210'),  # same stray zero before another country code
            ("'0905321234567", '+905321234567'),
            ('+971501234567', '+971501234567'),  # already clean
        ]:
            self.assertEqual(P.create({'name': 'T', 'phone': raw}).phone, expected, raw)
        # several numbers, text or nonsense are left for a person, never erased
        for raw in ('0501234567 / 0509876543', 'call me', '123'):
            self.assertEqual(P.create({'name': 'T', 'phone': raw}).phone, raw, raw)

    def test_phone_uses_partner_country(self):
        india = self.env.ref('base.in')
        partner = self.env['res.partner'].create({'name': 'T', 'phone': '98765 43210', 'country_id': india.id})
        self.assertEqual(partner.phone, '+919876543210')

    def test_name(self):
        P = self.env['res.partner']
        self.assertEqual(P.create({'name': 'JOHN  SMITH '}).name, 'John Smith')
        self.assertEqual(P.create({'name': "sara o'neil"}).name, "Sara O'Neil")
        self.assertEqual(P.create({'name': 'Ali McDonald'}).name, 'Ali McDonald')  # mixed case is trusted
        self.assertEqual(P.create({'name': 'ACME LLC', 'is_company': True}).name, 'ACME LLC')  # companies keep caps
        self.assertEqual(P.create({'name': 'محمد  علي'}).name, 'محمد علي')

    def test_write_formats_and_is_idempotent(self):
        partner = self.env['res.partner'].create({'name': 'Jane Roe'})
        partner.write({'email': 'JANE@X.COM', 'phone': '0501234567', 'name': 'JANE ROE'})
        self.assertEqual((partner.email, partner.phone, partner.name), ('jane@x.com', '+971501234567', 'Jane Roe'))
        partner.write({'phone': partner.phone, 'email': partner.email})
        self.assertEqual((partner.email, partner.phone), ('jane@x.com', '+971501234567'))
        partner.write({'is_company': True, 'name': 'JANE ROE LLC'})
        self.assertEqual(partner.name, 'JANE ROE LLC')

    def test_clean_up_existing(self):
        partner = self.env['res.partner'].create({'name': 'Old Contact'})
        bad = self.env['res.partner'].create({'name': 'Odd Phone'})
        self.env.cr.execute(
            "UPDATE res_partner SET name = 'OLD  CONTACT', email = 'Old@X.com', phone = '''0971501234567' WHERE id = %s",
            [partner.id])
        self.env.cr.execute("UPDATE res_partner SET phone = '050 1 / 051 2' WHERE id = %s", [bad.id])
        self.env.invalidate_all()

        changes, unreadable = self.env['res.partner']._sgc_format_existing()  # report only
        mine = {(i, f): new for i, f, _old, new in changes if i in (partner.id, bad.id)}
        self.assertEqual(mine, {(partner.id, 'name'): 'Old Contact', (partner.id, 'email'): 'old@x.com',
                                (partner.id, 'phone'): '+971501234567'})
        self.assertIn((bad.id, '050 1 / 051 2'), unreadable)
        self.assertEqual(partner.email, 'Old@X.com')  # dry run wrote nothing

        self.env['res.partner']._sgc_format_existing(dry_run=False)
        self.assertEqual((partner.name, partner.email, partner.phone), ('Old Contact', 'old@x.com', '+971501234567'))
        self.assertEqual(bad.phone, '050 1 / 051 2')  # unreadable stays as typed
        again = self.env['res.partner']._sgc_format_existing()[0]
        self.assertFalse([c for c in again if c[0] in (partner.id, bad.id)])  # second run finds nothing
