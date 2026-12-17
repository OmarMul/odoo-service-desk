from odoo import api, fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    device_ids = fields.One2many(
        "service.desk.device",
        "partner_id",
        string="Devices",
    )
    ticket_ids = fields.One2many(
        "service.desk.ticket",
        "partner_id",
        string="Service Tickets",
    )
    device_count = fields.Integer(compute="_compute_service_counts")
    ticket_count = fields.Integer(compute="_compute_service_counts")

    @api.depends("device_ids", "ticket_ids")
    def _compute_service_counts(self):
        for partner in self:
            partner.device_count = len(partner.device_ids)
            partner.ticket_count = len(partner.ticket_ids)