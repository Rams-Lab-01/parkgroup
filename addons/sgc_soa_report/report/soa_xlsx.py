# -*- coding: utf-8 -*-
"""Native Excel workbook for the Statement of Account.

Four sheets, all fed by the same ``sgc.soa.service.prepare`` dataset as the
PDF: Summary, Transactions, Payments & Allocations, Ageing.  The cells are
typed (dates as dates, amounts as numbers with accounting number formats) so
the file can be pivoted, filtered and audited - not a screenshot of the PDF.
"""

from odoo import models

NAVY = "#0D2A48"
GOLD = "#B4945C"
GREY = "#7E8895"
TEXT = "#1B2B3F"
TINT = "#F1F5F8"
TINT2 = "#E9EEF4"
RULE = "#E2E6EB"

MONEY_FMT = "#,##0.00;(#,##0.00)"
DATE_FMT = "dd mmm yyyy"


class SoaXlsxReport(models.AbstractModel):
    _name = "report.sgc_soa_report.soa_report_xlsx"
    _inherit = "report.report_xlsx.abstract"
    _description = "Statement of Account (XLSX)"

    # ------------------------------------------------------------------
    # Entry point (report.report_xlsx.abstract contract)
    # ------------------------------------------------------------------
    def generate_xlsx_report(self, workbook, data, docs):
        for index, wizard in enumerate(docs):
            suffix = "" if index == 0 else " %s" % (index + 1)
            dataset = wizard._prepare_data()
            self._sheet_summary(workbook, dataset, wizard, suffix)
            self._sheet_transactions(workbook, dataset, wizard, suffix)
            self._sheet_payments(workbook, dataset, wizard, suffix)
            self._sheet_ageing(workbook, dataset, wizard, suffix)

    # ------------------------------------------------------------------
    # Formats
    # ------------------------------------------------------------------
    def _formats(self, workbook):
        return {
            "title": workbook.add_format({
                "font_name": "Calibri", "font_size": 15, "bold": True,
                "font_color": "#FFFFFF", "bg_color": NAVY, "valign": "vcenter",
                "indent": 1}),
            "subtitle": workbook.add_format({
                "font_size": 9.5, "font_color": GREY, "italic": False}),
            "section": workbook.add_format({
                "font_size": 11, "bold": True, "font_color": NAVY,
                "bottom": 2, "bottom_color": GOLD}),
            "label": workbook.add_format({
                "font_size": 9, "bold": True, "font_color": GREY}),
            "text": workbook.add_format({"font_size": 10, "font_color": TEXT}),
            "text_bold": workbook.add_format({
                "font_size": 10, "bold": True, "font_color": NAVY}),
            "head": workbook.add_format({
                "font_size": 8.5, "bold": True, "font_color": "#FFFFFF",
                "bg_color": NAVY, "border": 1, "border_color": NAVY,
                "align": "left", "valign": "vcenter", "text_wrap": True}),
            "head_right": workbook.add_format({
                "font_size": 8.5, "bold": True, "font_color": "#FFFFFF",
                "bg_color": NAVY, "border": 1, "border_color": NAVY,
                "align": "right", "valign": "vcenter", "text_wrap": True}),
            "cell": workbook.add_format({
                "font_size": 9.5, "font_color": TEXT, "border": 1,
                "border_color": RULE, "valign": "top"}),
            "cell_alt": workbook.add_format({
                "font_size": 9.5, "font_color": TEXT, "border": 1,
                "border_color": RULE, "bg_color": TINT, "valign": "top"}),
            "date": workbook.add_format({
                "font_size": 9.5, "font_color": TEXT, "border": 1,
                "border_color": RULE, "num_format": DATE_FMT, "valign": "top"}),
            "date_alt": workbook.add_format({
                "font_size": 9.5, "font_color": TEXT, "border": 1,
                "border_color": RULE, "bg_color": TINT,
                "num_format": DATE_FMT, "valign": "top"}),
            "money": workbook.add_format({
                "font_size": 9.5, "font_color": TEXT, "border": 1,
                "border_color": RULE, "num_format": MONEY_FMT, "valign": "top"}),
            "money_alt": workbook.add_format({
                "font_size": 9.5, "font_color": TEXT, "border": 1,
                "border_color": RULE, "bg_color": TINT,
                "num_format": MONEY_FMT, "valign": "top"}),
            "money_bold": workbook.add_format({
                "font_size": 10, "bold": True, "font_color": NAVY,
                "num_format": MONEY_FMT, "top": 2, "top_color": GOLD}),
            "money_white": workbook.add_format({
                "font_size": 10, "bold": True, "font_color": "#FFFFFF",
                "bg_color": NAVY, "num_format": MONEY_FMT}),
            "row_open": workbook.add_format({
                "font_size": 9.5, "bold": True, "font_color": NAVY,
                "bg_color": TINT2, "border": 1, "border_color": RULE}),
            "row_open_money": workbook.add_format({
                "font_size": 9.5, "bold": True, "font_color": NAVY,
                "bg_color": TINT2, "border": 1, "border_color": RULE,
                "num_format": MONEY_FMT}),
            "row_close": workbook.add_format({
                "font_size": 10, "bold": True, "font_color": "#FFFFFF",
                "bg_color": NAVY, "border": 0}),
            "note": workbook.add_format({
                "font_size": 8.5, "font_color": GREY, "text_wrap": True,
                "valign": "top"}),
            "total_label": workbook.add_format({
                "font_size": 10, "bold": True, "font_color": NAVY,
                "top": 2, "top_color": GOLD}),
        }

    # ------------------------------------------------------------------
    # Summary
    # ------------------------------------------------------------------
    def _sheet_summary(self, workbook, data, wizard, suffix):
        ws = workbook.add_worksheet("Summary" + suffix)
        f = self._formats(workbook)
        ws.set_tab_color(NAVY)
        ws.hide_gridlines(2)
        ws.set_column("A:A", 30)
        ws.set_column("B:B", 26)
        ws.set_column("C:C", 18)
        ws.set_column("D:D", 18)

        ws.merge_range("A1:D1", "STATEMENT OF ACCOUNT", f["title"])
        ws.set_row(0, 26)
        ws.merge_range(
            "A2:D2",
            "%s statement  -  %s  -  %s to %s" % (
                data["type_label"],
                data["company"].name,
                wizard._fmt_date(data["date_from"]),
                wizard._fmt_date(data["date_to"])),
            f["subtitle"])

        row = 3
        ws.write(row, 0, "STATEMENT TO", f["section"])
        ws.merge_range(row, 1, row, 3, "", f["section"])
        row += 1
        pairs = [
            ("Partner", data["partner_display"]["name"]),
            ("Partner reference", data["partner_display"]["ref"]),
            ("VAT number", data["partner_display"]["vat"]),
            ("Address", ", ".join(filter(None, [
                data["partner_display"]["street"],
                data["partner_display"]["street2"],
                data["partner_display"]["city"],
                data["partner_display"]["country"]]))),
            ("Statement no.", data["reference"]),
            ("Issued on", wizard._fmt_date(data["generated_on"])),
            ("Company", data["company_display"]["name"]),
            ("Currency", data["currency"].name),
            ("Period", "%s to %s" % (
                wizard._fmt_date(data["date_from"]),
                wizard._fmt_date(data["date_to"]))),
        ]
        if data["unit_applied"]:
            pairs.append(("Unit filter", ", ".join(data["unit_names"])))
        for label, value in pairs:
            ws.write(row, 0, label.upper(), f["label"])
            ws.merge_range(row, 1, row, 3, value or "", f["text"])
            row += 1

        row += 1
        ws.write(row, 0, "BALANCE SUMMARY", f["section"])
        ws.merge_range(row, 1, row, 3, "", f["section"])
        row += 1
        ws.write(row, 0, "Description", f["head"])
        ws.merge_range(row, 1, row, 3, "Amount (%s)" % data["currency"].name,
                       f["head_right"])
        row += 1
        summary = [
            ("Opening balance", data["opening"]),
            ("Invoiced / debits in period", data["movements_debit"]),
            ("Payments / credits in period", data["movements_credit"]),
            ("Net movement", data["net_movements"]),
        ]
        for label, value in summary:
            ws.write(row, 0, label, f["cell"])
            ws.merge_range(row, 1, row, 3, value, f["money"])
            row += 1
        ws.write(row, 0, "Closing balance", f["row_close"])
        ws.merge_range(row, 1, row, 3, data["closing"], f["money_white"])
        row += 2

        ws.write(row, 0, "OUTSTANDING AT PERIOD END", f["section"])
        ws.merge_range(row, 1, row, 3, "", f["section"])
        row += 1
        outstanding = [
            ("Open debit documents", data["doc_debit_open"]),
            ("Credit balances", data["doc_credit_open"]),
            ("Net outstanding", data["net_open"]),
            ("Unapplied payment balance", data["unapplied_total"]),
        ]
        for label, value in outstanding:
            ws.write(row, 0, label, f["cell"])
            ws.merge_range(row, 1, row, 3, value, f["money"])
            row += 1

        row += 1
        ws.write(row, 0, "AUDIT TRAIL", f["section"])
        ws.merge_range(row, 1, row, 3, "", f["section"])
        row += 1
        audit = [
            ("Documents in scope", data["moves_count"]),
            ("Movements in period", len(data["rows"])),
            ("Open documents at cut-off", len(data["docs_open"])),
            ("Ledger integrity difference", data["integrity_delta"]),
        ]
        for label, value in audit:
            ws.write(row, 0, label, f["cell"])
            if isinstance(value, float):
                ws.merge_range(row, 1, row, 3, value, f["money"])
            else:
                ws.merge_range(row, 1, row, 3, value, f["text"])
            row += 1

        row += 1
        ws.merge_range(row, 0, row, 3,
                       "Computed from posted accounting entries in %s. Opening and closing "
                       "balances are ledger balances at the period start and end date; "
                       "outstanding documents are measured at the same cut-off, using the "
                       "payment allocations recorded up to that date." % data["currency"].name,
                       f["note"])
        self._print_setup(ws, data)

    # ------------------------------------------------------------------
    # Transactions
    # ------------------------------------------------------------------
    def _sheet_transactions(self, workbook, data, wizard, suffix):
        ws = workbook.add_worksheet("Transactions" + suffix)
        f = self._formats(workbook)
        ws.set_tab_color(GOLD)
        ws.hide_gridlines(2)
        show_units = data["show_units"]
        columns = ["DATE", "DOCUMENT", "TYPE", "REFERENCE", "UNIT", "DEBIT",
                   "CREDIT", "BALANCE", "%s AMT" % data["currency"].name,
                   "ORIG. CCY"]
        if not show_units:
            columns.remove("UNIT")
        widths = [12, 18, 14, 32, 16, 14, 14, 15, 14, 10]
        if not show_units:
            widths = [12, 18, 14, 32, 14, 14, 15, 14, 10]
        for idx, width in enumerate(widths):
            ws.set_column(idx, idx, width)

        row = 0
        for idx, label in enumerate(columns):
            is_num = label in ("DEBIT", "CREDIT", "BALANCE",
                               "%s AMT" % data["currency"].name)
            ws.write(row, idx, label, f["head_right"] if is_num else f["head"])
        ws.set_row(row, 22)

        col = {label: idx for idx, label in enumerate(columns)}
        row = 1
        # opening row
        ws.write(row, 0, "", f["row_open"])
        ws.write(row, 1, "Opening balance", f["row_open"])
        for label in ("TYPE", "REFERENCE"):
            ws.write(row, col[label], "", f["row_open"])
        if show_units:
            ws.write(row, col["UNIT"], "", f["row_open"])
        for label in ("DEBIT", "CREDIT"):
            ws.write(row, col[label], "", f["row_open"])
        ws.write(row, col["BALANCE"], data["opening"], f["row_open_money"])
        for label in ("%s AMT" % data["currency"].name, "ORIG. CCY"):
            ws.write(row, col[label], "", f["row_open"])
        row += 1

        first_data_row = row
        for idx, ln in enumerate(data["rows"]):
            alt = idx % 2
            base = "cell_alt" if alt else "cell"
            num = "money_alt" if alt else "money"
            dt = "date_alt" if alt else "date"
            ws.write_datetime(row, col["DATE"], ln["date"], f[dt])
            ws.write(row, col["DOCUMENT"], ln["doc_number"], f["text_bold"])
            ws.write(row, col["TYPE"], ln["label"], f[base])
            ws.write(row, col["REFERENCE"], ln["ref"], f[base])
            if show_units:
                ws.write(row, col["UNIT"],
                         ln["unit"].name if ln["unit"] else "", f[base])
            ws.write_number(row, col["DEBIT"], ln["debit"] or 0.0, f[num])
            ws.write_number(row, col["CREDIT"], ln["credit"] or 0.0, f[num])
            ws.write_number(row, col["BALANCE"], ln["balance"], f[num])
            ws.write_number(row, col["%s AMT" % data["currency"].name],
                            ln["doc_amount"] or 0.0, f[num])
            ws.write(row, col["ORIG. CCY"],
                     ln["doc_currency"].name if ln["doc_currency"] else "", f[base])
            row += 1
        last_data_row = row - 1

        ws.write(row, col["DOCUMENT"], "Closing balance", f["row_close"])
        for label in ("DATE", "TYPE", "REFERENCE", "UNIT"):
            if label in col:
                ws.write(row, col[label], "", f["row_close"])
        ws.write_number(row, col["DEBIT"], data["movements_debit"],
                        f["money_white"])
        ws.write_number(row, col["CREDIT"], data["movements_credit"],
                        f["money_white"])
        ws.write_number(row, col["BALANCE"], data["closing"], f["money_white"])
        for label in ("%s AMT" % data["currency"].name, "ORIG. CCY"):
            ws.write(row, col[label], "", f["row_close"])

        ws.freeze_panes(1, 0)
        if last_data_row >= first_data_row:
            ws.autofilter(0, 0, last_data_row, len(columns) - 1)
        ws.repeat_rows(0)
        self._print_setup(ws, data)

    # ------------------------------------------------------------------
    # Payments & allocations
    # ------------------------------------------------------------------
    def _sheet_payments(self, workbook, data, wizard, suffix):
        ws = workbook.add_worksheet("Payments" + suffix)
        f = self._formats(workbook)
        ws.set_tab_color("#8A5A2B")
        ws.hide_gridlines(2)
        ws.set_column("A:A", 12)
        ws.set_column("B:B", 22)
        ws.set_column("C:C", 14)
        ws.set_column("D:D", 26)
        ws.set_column("E:E", 16)

        headers = ["DATE", "PAYMENT", "TYPE", "APPLIED TO", "AMOUNT APPLIED"]
        for idx, label in enumerate(headers):
            ws.write(0, idx, label,
                     f["head_right"] if idx == 4 else f["head"])
        ws.set_row(0, 20)

        row = 1
        for idx, alloc in enumerate(data["allocations"]):
            alt = idx % 2
            base = "cell_alt" if alt else "cell"
            num = "money_alt" if alt else "money"
            dt = "date_alt" if alt else "date"
            ws.write_datetime(row, 0, alloc["date"], f[dt])
            ws.write(row, 1, alloc["payment_ref"], f["text_bold"])
            ws.write(row, 2, alloc["payment_label"], f[base])
            ws.write(row, 3, "%s  (%s)" % (alloc["applied_to"],
                                           alloc["applied_to_label"]), f[base])
            ws.write_number(row, 4, alloc["applied_amount"], f[num])
            row += 1

        if not data["allocations"]:
            ws.merge_range(row, 0, row, 4,
                           "No payment or credit applications in this period.",
                           f["cell"])
            row += 1

        row += 1
        ws.write(row, 0, "UNAPPLIED PAYMENTS AT PERIOD END", f["section"])
        ws.merge_range(row, 1, row, 4, "", f["section"])
        row += 1
        if data["unapplied_rows"]:
            ws.write(row, 0, "DATE", f["head"])
            ws.write(row, 1, "PAYMENT", f["head"])
            ws.write(row, 2, "TYPE", f["head"])
            ws.write(row, 3, "", f["head"])
            ws.write(row, 4, "UNAPPLIED", f["head_right"])
            row += 1
            for un in data["unapplied_rows"]:
                ws.write_datetime(row, 0, un["date"], f["date"])
                ws.write(row, 1, un["ref"], f["text_bold"])
                ws.write(row, 2, un["label"], f["cell"])
                ws.write(row, 3, "", f["cell"])
                ws.write_number(row, 4, un["unapplied"], f["money"])
                row += 1
            ws.write(row, 3, "Total unapplied", f["total_label"])
            ws.write_number(row, 4, data["unapplied_total"], f["money_bold"])
        else:
            ws.merge_range(row, 0, row, 4,
                           "All payment documents in the period are fully applied.",
                           f["cell"])

        ws.freeze_panes(1, 0)
        ws.repeat_rows(0)
        self._print_setup(ws, data)

    # ------------------------------------------------------------------
    # Ageing
    # ------------------------------------------------------------------
    def _sheet_ageing(self, workbook, data, wizard, suffix):
        ws = workbook.add_worksheet("Ageing" + suffix)
        f = self._formats(workbook)
        ws.set_tab_color("#4A6572")
        ws.hide_gridlines(2)
        ws.set_column("A:A", 30)
        ws.set_column("B:F", 14)
        ws.set_column("G:G", 30)

        ws.merge_range("A1:G1", "AGEING OF OUTSTANDING BALANCE", f["title"])
        ws.set_row(0, 24)
        ws.merge_range("A2:G2", "As at %s  -  %s" % (
            wizard._fmt_date(data["date_to"]), data["currency"].name),
            f["subtitle"])

        headers = ["", "NOT DUE", "1-30", "31-60", "61-90", "> 90", "TOTAL"]
        for idx, label in enumerate(headers):
            ws.write(2, idx, label,
                     f["head"] if idx == 0 else f["head_right"])
        for idx, key in enumerate(("not_due", "b1_30", "b31_60",
                                   "b61_90", "b90plus")):
            ws.write_number(3, idx + 1, data["ageing"][key], f["money"])
        ws.write(3, 0, "Outstanding documents", f["cell"])
        ws.write_number(3, 6, data["ageing_total"], f["money"])
        ws.write(4, 0, "Credit balances (not aged)", f["cell"])
        ws.write_number(4, 6, data["ageing"]["credits"], f["money"])
        ws.write(5, 0, "Net outstanding", f["row_open"])
        for idx in range(1, 6):
            ws.write(5, idx, "", f["row_open"])
        ws.write_number(5, 6, data["net_open"], f["row_open_money"])

        row = 7
        ws.write(row, 0, "OPEN DOCUMENTS AT PERIOD END", f["section"])
        ws.merge_range(row, 1, row, 6, "", f["section"])
        row += 1
        detail_headers = ["DATE", "DOCUMENT", "DUE", "DAYS LATE", "UNIT",
                          "OUTSTANDING", "REFERENCE"]
        units = data["show_units"]
        if not units:
            detail_headers.remove("UNIT")
        for idx, label in enumerate(detail_headers):
            ws.write(row, idx, label,
                     f["head_right"] if idx in (3, 5) else f["head"])
        row += 1
        buckets = {
            "not_due": "Not due", "b1_30": "1-30", "b31_60": "31-60",
            "b61_90": "61-90", "b90plus": "> 90", "credits": "Credit",
        }
        for idx, doc in enumerate(data["docs_open"]):
            alt = idx % 2
            base = "cell_alt" if alt else "cell"
            num = "money_alt" if alt else "money"
            dt = "date_alt" if alt else "date"
            ws.write_datetime(row, 0, doc["date"], f[dt])
            ws.write(row, 1, doc["doc_number"], f["text_bold"])
            if doc["due"]:
                ws.write_datetime(row, 2, doc["due"], f[dt])
            else:
                ws.write(row, 2, "", f[base])
            ws.write_number(row, 3, doc["overdue_days"] or 0, f[num])
            next_col = 4
            if units:
                ws.write(row, 4, doc["unit"].name if doc["unit"] else "",
                         f[base])
                next_col = 5
            ws.write_number(row, next_col, doc["residual"], f[num])
            ws.write(row, next_col + 1,
                     "%s  -  %s" % (doc["ref"] or "",
                                    buckets.get(doc["bucket"], "")), f[base])
            row += 1
        if not data["docs_open"]:
            ws.merge_range(row, 0, row, 6,
                           "No outstanding documents at the period end.", f["cell"])

        ws.freeze_panes(9, 0)
        self._print_setup(ws, data)

    # ------------------------------------------------------------------
    def _print_setup(self, ws, data):
        ws.set_paper(9)  # A4
        ws.set_margins(left=0.4, right=0.4, top=0.55, bottom=0.55)
        ws.set_header("&L&\"Calibri,Bold\"&9%s&R&\"Calibri\"&9Statement of Account"
                      % data["company"].name)
        ws.set_footer("&L&\"Calibri\"&8%s  %s&R&\"Calibri\"&8Page &P of &N"
                      % (data["reference"], data["partner_display"]["name"]))
        ws.fit_to_pages(1, 0)
        ws.set_landscape()
