# -*- coding: utf-8 -*-
"""19.0.2.142 - stop the SGC letterhead from printing over report bodies.

The tenant's report chrome lives in orphan ``sgc_brand`` views (the module
that created them is no longer installed, but the views and their XML IDs are
still live in the database):

  * ``sgc_brand.letterhead``  - repeated page header (logo, name, address, rule)
  * ``sgc_brand.footer``      - repeated page footer
  * ``sgc_brand.rep_*``       - per-report extensions that inject the header
                                before the ``.article`` / ``.o_pmg_doc`` div

Two defects made the header unreadable on the Installment Statement and on
other reports:

1. ``web.minimal_layout`` renders the extracted header/footer documents with
   ``<html style="height: 0">``.  The SGC letterhead never neutralised that
   (unlike ``property_report_letterhead``, which has always reset html/body
   height), so wkhtmltopdf measured the header as zero-height and painted it
   straight over the first body block.  Fix: reset the header/footer document
   box inside the letterhead/footer templates.

2. Several paperformats reserve less top margin than the letterhead needs
   (the installment statement had 12.7 mm for a ~16-17 mm header).  Fix: give
   those paperformats a 22 mm top margin.  Full-bleed documents (brochure /
   survey certificate, margin 0 + disable_shrinking) cannot take a running
   letterhead without a dedicated design, so their two injections are retired;
   their own templates already carry branding.

Both fixes are idempotent and safe on a database where the orphan
``sgc_brand`` views do not exist (they are simply skipped).
"""

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

_STYLE = (
    '<style>'
    'html, body { margin: 0 !important; padding: 0 !important;'
    ' height: auto !important; }'
    '#minimal_layout_report_headers, #minimal_layout_report_footers {'
    ' margin: 0 !important; padding: 0 !important; }'
    '</style>'
)

# marker used to detect an already-patched view
_MARKER = 'minimal_layout_report_headers'


def _patch_view(env, xmlid, opening_div):
    """Insert the document-box reset immediately after *opening_div*."""
    view = env.ref(xmlid, raise_if_not_found=False)
    if not view:
        _logger.info('19.0.2.142: %s not present, skipping', xmlid)
        return False
    arch = view.arch or ''
    if _MARKER in arch:
        _logger.info('19.0.2.142: %s already patched', xmlid)
        return False
    if opening_div not in arch:
        _logger.warning(
            '19.0.2.142: %s has no %r anchor; header reset not applied',
            xmlid, opening_div,
        )
        return False
    view.write({'arch': arch.replace(opening_div, opening_div + _STYLE, 1)})
    _logger.info('19.0.2.142: patched %s', xmlid)
    return True


def _raise_top(env, xmlid, minimum=22.0):
    """Ensure a paperformat reserves at least *minimum* mm above the body."""
    paperformat = env.ref(xmlid, raise_if_not_found=False)
    if not paperformat:
        return
    current = paperformat.margin_top or 0.0
    if current < minimum:
        paperformat.write({'margin_top': minimum})
        _logger.info(
            '19.0.2.142: %s margin_top %s -> %s',
            xmlid, current, minimum,
        )


def migrate(cr, version):
    env = api.Environment(cr, SUPERUSER_ID, {})

    # 1. Make the extracted header/footer documents size themselves.
    _patch_view(
        env, 'sgc_brand.letterhead',
        '<div class="header sgc-brand" style="padding: 14px 18px 12px 18px;">',
    )
    _patch_view(
        env, 'sgc_brand.footer',
        '<div class="footer sgc-brand">',
    )

    # 2. Reports that inject the SGC letterhead need a real top band.
    #    Full-bleed paperformats (margin 0 + disable_shrinking) are skipped:
    #    their templates already provide their own cover branding.
    for xmlid in (
        'sgc_offplan_rental_property_management.paperformat_property_installment_statement',
        'eh_uae_payroll_wps.paperformat_uae_payslip',
        'om_account_cash_forecast.paperformat_cash_forecast',
        'eh_account_dynamic_reports.paperformat_eh_dynamic_report',
    ):
        _raise_top(env, xmlid, 22.0)

    # The brochure and the survey certificate are deliberately full-bleed
    # (0 mm margins + disable_shrinking) and already carry their own
    # branding. A running letterhead cannot be placed in a zero-height top
    # margin without printing over the cover, so retire the two injections
    # rather than leave a broken header. Re-enable them only together with
    # a full-bleed-specific header design.
    for xmlid in (
        'sgc_brand.rep_property_brochure',
        'sgc_brand.rep_certifications',
    ):
        views = env['ir.ui.view'].search([('name', '=', xmlid)])
        for view in views:
            if view.active:
                view.active = False
                _logger.info('19.0.2.142: deactivated %s (full-bleed report)', xmlid)

    # Keep the installment statement's bottom band clear too: its own footer
    # is ~10 mm tall, and 16 mm leaves a small but clean gap.
    paperformat = env.ref(
        'sgc_offplan_rental_property_management.paperformat_property_installment_statement',
        raise_if_not_found=False,
    )
    if paperformat and (paperformat.margin_bottom or 0.0) < 16.0:
        paperformat.write({'margin_bottom': 16.0})
        _logger.info('19.0.2.142: installment statement margin_bottom -> 16')

    # Keep the HTML preview's @page rule in step with the paperformat (the PDF
    # uses the paperformat; the preview uses the CSS). Only touches the old
    # full-bleed value, so it is safe to re-run.
    template = env.ref(
        'sgc_offplan_rental_property_management.sale_contract_installment_plan_template',
        raise_if_not_found=False,
    )
    if template:
        arch = template.arch or ''
        old_page = '@page { margin: 12.7mm;'
        new_page = '@page { margin: 22mm 12.7mm 16mm 12.7mm;'
        if old_page in arch:
            template.write({'arch': arch.replace(old_page, new_page, 1)})
            _logger.info('19.0.2.142: installment template @page updated')

    _logger.info('19.0.2.142: report header/footer overlap fix applied')