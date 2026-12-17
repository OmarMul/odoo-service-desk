from odoo import api, fields, models


class ServiceTicket(models.Model):
    _name = "service.desk.ticket"
    _description = "Service Desk Ticket"
    _order = "priority desc, id desc"

    reference = fields.Char(
        required=True,
        copy=False,
        readonly=True,
        default="New",
    )
    name = fields.Char(string="Subject", required=True)
    description = fields.Text()
    partner_id = fields.Many2one(
        "res.partner",
        string="Customer",
        required=True,
        ondelete="restrict",
    )
    device_id = fields.Many2one(
        "service.desk.device",
        string="Device",
        required=True,
        domain="[('partner_id', '=', partner_id)]",
        ondelete="restrict",
    )
    category_id = fields.Many2one(
        "service.desk.device.category",
        related="device_id.category_id",
        store=True,
        readonly=True,
    )
    technician_id = fields.Many2one(
        "service.desk.technician",
        string="Technician",
        index=True,
        ondelete="set null",
    )
    priority = fields.Selection(
        [
            ("0", "Low"),
            ("1", "Normal"),
            ("2", "High"),
            ("3", "Urgent"),
        ],
        default="1",
        required=True,
    )
    state = fields.Selection(
        [
            ("new", "New"),
            ("assigned", "Assigned"),
            ("in_repair", "In Repair"),
            ("waiting", "Waiting"),
            ("done", "Done"),
            ("cancelled", "Cancelled"),
        ],
        default="new",
        required=True,
        index=True,
    )
    deadline = fields.Datetime()
    is_overdue = fields.Boolean(compute="_compute_is_overdue")

    @api.depends("deadline", "state")
    def _compute_is_overdue(self):
        now = fields.Datetime.now()
        for ticket in self:
            ticket.is_overdue = bool(
                ticket.deadline
                and ticket.deadline < now
                and ticket.state not in ("done", "cancelled")
            )

    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        if self.device_id and self.device_id.partner_id != self.partner_id:
            self.device_id = False

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("reference", "New") == "New":
                vals["reference"] = (
                    self.env["ir.sequence"].next_by_code("service.desk.ticket")
                    or "New"
                )
        return super().create(vals_list)