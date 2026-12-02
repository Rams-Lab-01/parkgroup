"""Check (always rolled back): with sgc_property.installment_account.<company> set, a generated installment invoice of
that company books its line on that account; a company without the parameter keeps the product's account.
Run in `odoo shell` with the changed module loaded. Prints the accounts used."""
su = env(su=True, context={"allowed_company_ids": env["res.company"].sudo().search([]).ids})  # noqa: F821
ICP = su["ir.config_parameter"]
ICP.set_param("sgc_property.installment_account.1", "1041")
Line = su["sale.contract.installment"] if "sale.contract.installment" in su else None
print("model", Line and Line._name)
for co in (1, 65):
    l = Line.search([("contract_id.company_id", "=", co), ("invoice_id", "=", False), ("contract_id.buyer_id", "!=", False)], limit=1)
    if not l:
        print("company", co, "no open installment"); continue
    l.with_company(co)._generate_invoices(post=False)
    inv = l.invoice_id
    print("company", co, "invoice line account:", inv.invoice_line_ids.account_id.mapped("name"), "| expected", "Unearned Income" if co == 1 else "product account")
su.cr.rollback()
print("ROLLED BACK")
