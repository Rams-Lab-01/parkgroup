# -*- coding: utf-8 -*-
"""XLSX generator for the Commission Partner Statement.

Registered as `report.<report_name>` because ir.actions.report._render_xlsx
resolves the model that way.  Reuses the wizard's _get_commission_data() so the
spreadsheet and the PDF cannot drift apart.
"""
from odoo import models


class CommissionPartnerStatementXlsx(models.AbstractModel):
    _name = 'report.sgc_commission.commission_partner_statement_report_xlsx'
    _inherit = 'report.report_xlsx.abstract'
    _description = 'Commission Partner Statement (XLSX)'

    def generate_xlsx_report(self, workbook, data, wizards):
        bold = workbook.add_format({'bold': True})
        money = workbook.add_format({'num_format': '#,##0.00'})
        for wizard in wizards:
            sheet = workbook.add_worksheet('Commission Statement')
            for col, head in enumerate(('Date', 'Partner', 'Sale Order', 'Status', 'Commission')):
                sheet.write(0, col, head, bold)
            row, total = 1, 0.0
            for line in wizard._get_commission_data():
                sheet.write(row, 0, line['date_display'])
                sheet.write(row, 1, line['partner_name'])
                sheet.write(row, 2, line['sale_order'])
                sheet.write(row, 3, line['state'])
                sheet.write(row, 4, line['commission_amount'], money)
                total += line['commission_amount']
                row += 1
            sheet.write(row, 3, 'Total', bold)
            sheet.write(row, 4, total, money)
