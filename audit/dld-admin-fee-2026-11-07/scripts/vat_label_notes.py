# Odoo shell on sgc_mt_parkgroup. Label-only VAT reclassification (owner, 8 Nov 2026):
# posts one internal note on each Park Residency Admin/Oqood fee invoice that carries 5% VAT.
# Nothing else changes: amounts, taxes and postings stay as they are. Skips invoices already noted.
# Commits only with X_COMMIT=1. Prints the ids of the notes it posted (undo: unlink those mail.message ids).
import os
MARK = 'VAT classification (8 Nov 2026)'
IDS = [17249, 17251, 16698, 16700, 7340, 7343, 17481, 17487, 448, 451, 474, 475, 477, 11655, 17240, 17245, 413, 414, 439, 442, 17228, 17232, 456, 447, 459, 460, 461, 466, 17008, 16495, 702, 784, 16520, 16522, 914, 924, 938, 940, 948, 953, 964, 967, 984, 11763, 16530, 16531, 17269, 17272, 917, 920, 990, 993, 16771, 16852, 16937, 16981, 1121, 1122, 1124, 1125, 1128, 1129, 4041, 4042, 14357, 14358, 14329, 14340, 14355, 14023, 14057, 14059, 14360, 14363, 14387, 14389, 14927, 14928, 15097, 15098, 15154, 15157, 16096, 16099, 15660, 15662, 17000, 17004, 16295, 16296, 16298, 16300, 16313, 16314, 16509, 16512]
BODY = ('<p><b>' + MARK + ':</b> real estate fee, no VAT applies (owner rule 8 Nov 2026). '
        'The 5% VAT on this invoice was charged in error. This note relabels it only; '
        'the amounts, taxes and postings are unchanged. Register: audit/dld-admin-fee-2026-11-07/'
        'vat_classification_register_20261108.csv</p>')
moves = env['account.move'].browse(IDS).exists()
assert len(moves) == 96 and set(moves.company_id.mapped('name')) == {'PARK RESIDENCY REAL ESTATE DEVELOPMENT LLC'}, moves.company_id.mapped('name')
posted, skipped = [], 0
for m in moves:
    assert m.state == 'posted' and m.amount_tax, m.name
    if any(MARK in (msg.body or '') for msg in m.message_ids):
        skipped += 1; continue
    msg = m.with_context(mail_notify_force_send=False).message_post(body=BODY, subtype_xmlid='mail.mt_note', message_type='comment')
    posted.append(msg.id)
print('posted', len(posted), 'skipped', skipped, 'message ids', posted)
if os.environ.get('X_COMMIT') == '1':
    env.cr.commit(); print('COMMITTED')
else:
    env.cr.rollback(); print('ROLLED BACK')
