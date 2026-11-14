from odoo import fields, models


class PropertyProject(models.Model):
    _inherit = 'property.project'

    map_url = fields.Char(
        string='Google Maps URL',
        help='Link to this project on Google Maps. Printed on the Sales Offer next to the '
             'project location. Empty: the link is built from the project coordinates.')

    def _sgc_map_url(self):
        """Google Maps link for the project: the typed URL, else one from the coordinates."""
        self.ensure_one()
        if self.map_url:
            return self.map_url
        if self.geo_latitude and self.geo_longitude:
            return 'https://www.google.com/maps/search/?api=1&query=%s,%s' % (self.geo_latitude, self.geo_longitude)
        return False
