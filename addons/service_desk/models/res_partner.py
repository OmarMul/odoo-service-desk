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
        device_counts = {}
        ticket_counts = {}
        if self.ids:
            device_rows = self.env["service.desk.device"]._read_group(
                domain=[("partner_id", "in", self.ids)],
                groupby=["partner_id"],
                aggregates=["__count"],
            )
            ticket_rows = self.env["service.desk.ticket"]._read_group(
                domain=[("partner_id", "in", self.ids)],
                groupby=["partner_id"],
                aggregates=["__count"],
            )
            device_counts = {partner.id: count for partner, count in device_rows}
            ticket_counts = {partner.id: count for partner, count in ticket_rows}
        for partner in self:
            partner.device_count = device_counts.get(partner.id, 0)
            partner.ticket_count = ticket_counts.get(partner.id, 0)