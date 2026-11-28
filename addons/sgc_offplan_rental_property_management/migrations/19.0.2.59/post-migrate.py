# 19.0.2.59 post-migrate.
# Entry 48 verification: the deploy is only complete if the new field is
# registered in the model AND the QR reference actually landed in the form view
# plus the four publishing templates. A deploy that ran with stale sources
# exits 0 and would leave these absent, so both are asserted and logged here.
#
# The field is Binary(attachment=True): values live in ir_attachment and no
# property_details SQL column is created, so existence is probed through
# ir_model_fields (verified on scratch 2026-09-20 after a false ERROR from an
# information_schema probe).
import logging

_logger = logging.getLogger(__name__)
VERSION = '19.0.2.59'
MIN_WIRED_VIEWS = 5  # form + website + portal + standard brochure + luxury brochure


def migrate(cr, version):
    cr.execute("""
        SELECT ttype FROM ir_model_fields
         WHERE model = 'property.details' AND name = 'trakheesi_qr_code'
    """)
    row = cr.fetchone()
    field_type = row[0] if row else None
    _logger.info('19.0.2.59: property.details.trakheesi_qr_code registered as %r '
                 '(expected binary; attachment=True, so no SQL column is created)',
                 field_type)

    cr.execute("""
        SELECT count(*) FROM ir_ui_view
         WHERE arch_db->>'en_US' LIKE '%trakheesi_qr_code%'
    """)
    wired_views = cr.fetchone()[0]
    _logger.info('19.0.2.59: views/templates referencing trakheesi_qr_code = %s (expected >= %s)',
                 wired_views, MIN_WIRED_VIEWS)

    if field_type != 'binary' or wired_views < MIN_WIRED_VIEWS:
        _logger.error('19.0.2.59: Trakheesi QR wiring incomplete (field_type=%r, wired_views=%s)',
                      field_type, wired_views)
