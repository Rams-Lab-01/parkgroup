import re

from odoo import fields, models


class SaleContract(models.Model):
    _inherit = "sale.contract"

    # ------------------------------------------------------------------
    # Overdue data helpers (used by the email template)
    # ------------------------------------------------------------------
    def _get_overdue_invoices(self):
        """Posted, still-open customer invoices whose due date has passed."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        return self.invoice_ids.filtered(
            lambda inv: inv.move_type == "out_invoice"
            and inv.state == "posted"
            and inv.amount_residual > 0
            and inv.invoice_date_due
            and inv.invoice_date_due < today
        ).sorted(key=lambda inv: (inv.invoice_date_due, inv.name or ""))

    def _overdue_invoice_label(self, invoice):
        """Human label for an overdue invoice (fee name or installment)."""
        preferred = {"Admin Fee", "DLD", "Oqood Charges"}
        for line in invoice.invoice_line_ids:
            name = re.sub(r"^\[PRES\]\s*", "", line.product_id.name or line.name or "")
            if name in preferred:
                return {"DLD": "DLD Fee"}.get(name, name)
        for name in invoice.invoice_line_ids.mapped("name"):
            text = re.sub(r"\s*-\s*INV/\d{4}/\d+\s*\[PRES\]\s*$", "", name or "")
            text = re.sub(r"^\[PRES\]\s*", "", text)
            text = re.sub(r"^OC/\d{4}/\d+\s*-\s*", "", text)
            if text.strip():
                return text.strip()
        return "Installment"

    def get_overdue_followup(self):
        """All values rendered by the email template, pre-formatted."""
        self.ensure_one()
        today = fields.Date.context_today(self)
        rows = []
        total_overdue = 0.0
        for inv in self._get_overdue_invoices():
            amount = inv.amount_residual
            total_overdue += amount
            days = (today - inv.invoice_date_due).days
            rows.append({
                "label": self._overdue_invoice_label(inv),
                "number": re.sub(r"\s*\[PRES\]\s*$", "", inv.name or ""),
                "due_date": inv.invoice_date_due.strftime("%d %b %Y"),
                "days": days,
                "amount": f"{amount:,.2f}",
            })

        fees = self.env["sale.contract.fee"].search([("contract_id", "=", self.id)])
        by_kind = {fee.fee_kind: fee.amount for fee in fees}
        fee_admin = by_kind.get("admin", 0.0)
        fee_dld = by_kind.get("dld", 0.0)
        fee_oqood = by_kind.get("oqood", 0.0)
        fees_total = fee_admin + fee_dld + fee_oqood

        price = self.sale_price or 0.0
        total_due = price + fees_total
        total_paid = (self.total_paid or 0.0) + (self.total_paid_fees or 0.0)
        outstanding = total_due - total_paid

        company = self.company_id
        company_partner = company.partner_id
        company_address = ", ".join(
            part for part in (company_partner.street, company_partner.street2, company_partner.city) if part
        )
        company_line = " · ".join(
            part for part in (company.name, company_address, company.phone) if part
        )
        footer_parts = [company_partner.city] if company_partner.city else []
        footer_parts.append("UAE")
        if company.phone:
            footer_parts.append(company.phone)
        company_footer = " · ".join(footer_parts)

        return {
            "buyer": self.buyer_name or self.buyer_id.name or "",
            "unit": self.property_id.name or "",
            "project": (self.property_id.project_id.name or company.name or "").upper(),
            "company_name": company.name or "",
            "company_line": company_line,
            "company_footer": company_footer,
            "invoices": rows,
            "total_overdue": f"{total_overdue:,.2f}",
            "price": f"{price:,.2f}",
            "fee_admin": f"{fee_admin:,.2f}",
            "fee_dld": f"{fee_dld:,.2f}",
            "fee_oqood": f"{fee_oqood:,.2f}",
            "fees_total": f"{fees_total:,.2f}",
            "total_due": f"{total_due:,.2f}",
            "total_paid": f"{total_paid:,.2f}",
            "outstanding": f"{outstanding:,.2f}",
            "as_of": today.strftime("%d %B %Y"),
        }

    # ------------------------------------------------------------------
    # Action: open the standard Odoo mail composer with the template
    # ------------------------------------------------------------------
    def action_send_overdue_email(self):
        self.ensure_one()
        template = self.env.ref(
            "sgc_park_overdue_mail.mail_template_park_overdue_followup",
            raise_if_not_found=False,
        )
        action = {
            "type": "ir.actions.act_window",
            "name": "Overdue Payment Reminder",
            "res_model": "mail.compose.message",
            "view_mode": "form",
            "view_id": self.env.ref("mail.email_compose_message_wizard_form").id,
            "target": "new",
            "context": dict(
                self.env.context,
                default_model=self._name,
                default_composition_mode="comment",
                active_model=self._name,
                active_id=self.id,
                active_ids=[self.id],
            ),
        }
        if template:
            action["context"]["default_template_id"] = template.id
        return action