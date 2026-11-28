# -*- coding: utf-8 -*-
"""Report brand helpers: embed the report fonts and the DLD/RERA logo
assets directly in the QWeb page.

wkhtmltopdf 0.12.6 (patched Qt) cannot fetch a font by URL and the print
container has no Arabic font installed, so the Arabic/Latin faces are
inlined as data URIs in an ``@font-face`` block (the same technique the
Annual Report pack uses).  The logos are inlined as PNG data URIs so the
per-page header does not depend on the web server being reachable from
wkhtmltopdf.
"""
import base64
import functools

from markupsafe import Markup

from odoo import models
from odoo.tools import file_open

_MODULE = 'sgc_offplan_rental_property_management'

# (family, weight, file stem) - static TTFs shipped in static/fonts
_FONTS = (
    ('PMGSans', 400, 'NS-Regular'),
    ('PMGSans', 600, 'NS-SemiBold'),
    ('PMGSans', 700, 'NS-Bold'),
    ('PMGArabic', 400, 'NotoNaskhArabic-Regular'),
    ('PMGArabic', 600, 'NotoNaskhArabic-SemiBold'),
    ('PMGArabic', 700, 'NotoNaskhArabic-Bold'),
)

# report logo keys -> file name in static/img/dld
_LOGOS = {
    'gov_dubai_red': 'gov_dubai_red.png',
    'gov_dubai': 'gov_dubai.png',
    'rera': 'rera.png',
    'dld_full': 'dld_full.png',
    'dld_seal': 'dld_seal.png',
}


@functools.lru_cache(maxsize=None)
def _font_css():
    """@font-face rules with the font files inlined, read once per worker."""
    rules = []
    for family, weight, name in _FONTS:
        with file_open('%s/static/fonts/%s.ttf' % (_MODULE, name), 'rb') as handle:
            data = base64.b64encode(handle.read()).decode()
        rules.append(
            "@font-face{font-family:'%s';font-weight:%s;font-style:normal;"
            "src:url(data:font/ttf;base64,%s) format('truetype');}" % (family, weight, data)
        )
    return Markup('\n').join(Markup(rule) for rule in rules)


@functools.lru_cache(maxsize=None)
def _logo_uri(name):
    """data: URI for one of the official report logos, read once per worker."""
    with file_open('%s/static/img/dld/%s' % (_MODULE, _LOGOS[name]), 'rb') as handle:
        return 'data:image/png;base64,' + base64.b64encode(handle.read()).decode()


class ResCompany(models.Model):
    _inherit = 'res.company'

    def _pmg_font_css(self):
        """Callable from QWeb as ``env.company._pmg_font_css()``."""
        return _font_css()

    def _pmg_logo(self, name):
        """Callable from QWeb as ``env.company._pmg_logo('dld_full')``."""
        return _logo_uri(name)
