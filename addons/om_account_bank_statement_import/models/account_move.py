from odoo import models


class AccountMove(models.Model):
    _inherit = 'account.move'

    def _om_statement_sequence_prefix(self):
        """ The entry of a bank statement line is numbered in the journal's own code (BNK1/2026/00001), never
        after the last number of the journal: on a journal numbered by another system (a mirror whose entries
        carry payment numbers) the next of those numbers can already belong to a payment. """
        if self.statement_line_id and self.journal_id and self.date:
            return '%s/%s/' % (self.journal_id.code, self.date.year)
        return None

    def _get_last_sequence_domain(self, relaxed=False):
        prefix = self._om_statement_sequence_prefix()
        if not prefix:
            return super()._get_last_sequence_domain(relaxed)
        return ("WHERE journal_id = %(journal_id)s AND sequence_prefix = %(om_prefix)s",
                {'journal_id': self.journal_id.id, 'om_prefix': prefix})

    def _get_starting_sequence(self):
        prefix = self._om_statement_sequence_prefix()
        return prefix + '00000' if prefix else super()._get_starting_sequence()
