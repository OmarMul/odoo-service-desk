from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.translate import _



class Device(models.Model):
    _name = "service.desk.device"
    _description = "Customer Device"

    name = fields.Char(string="Device Name", required=True)
    serial_number = fields.Char(required=True, index=True)
    category_id = fields.Many2one(
        "service.desk.device.category",
        string="Category",
        required=True,
        ondelete="restrict",
    )

    partner_id = fields.Many2one(
        "res.partner",
        string="Customer",
        required=True,
        ondelete="cascade"
    )
    purchase_date = fields.Date()
    warranty_expiry = fields.Date()
    under_warranty = fields.Boolean(
        string="Under Warranty",
        compute="_compute_under_warranty",
    )
    ticket_ids = fields.One2many(
        "service.desk.ticket",
        "device_id",
        string="Tickets",
    )
    ticket_count = fields.Integer(compute="_compute_ticket_count")

    _serial_uniq = models.Constraint(
        "UNIQUE(serial_number)",
        "Serial number must be unique.",
    )

    @api.depends("warranty_expiry")
    def _compute_under_warranty(self):
        today = fields.Date.context_today(self)
        for device in self:
            device.under_warranty = bool(
                device.warranty_expiry and today <= device.warranty_expiry
            )

    @api.depends("ticket_ids")
    def _compute_ticket_count(self):
        counts = {}
        if self.ids:
            rows = self.env["service.desk.ticket"]._read_group(
                domain=[("device_id", "in", self.ids)],
                groupby=["device_id"],
                aggregates=["__count"],
            )
            counts = {device.id: count for device, count in rows}
        for device in self:
            device.ticket_count = counts.get(device.id, 0)

    @api.constrains("purchase_date", "warranty_expiry")
    def _check_warranty_dates(self):
        for device in self:
            if (
                device.purchase_date
                and device.warranty_expiry
                and device.warranty_expiry < device.purchase_date
            ):
                raise ValidationError(
                    _("Warranty expiry date cannot be earlier than purchase date.")
                )