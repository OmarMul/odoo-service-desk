from odoo import api, fields, models


class Technician(models.Model):
    _name = "service.desk.technician"
    _description = "Service Desk Technician"

    name = fields.Char(required=True)
    user_id = fields.Many2one(
        "res.users",
        string="Odoo User",
        required=True,
        ondelete="restrict",
    )
    skill_category_ids = fields.Many2many(
        "service.desk.device.category",
        string="Skill Categories",
    )
    max_concurrent_tickets = fields.Integer(default=5, required=True)
    active = fields.Boolean(default=True)
    ticket_ids = fields.One2many(
        "service.desk.ticket",
        "technician_id",
        string="Tickets"
    )

    active_ticket_count = fields.Integer(
        string="Open Tickets",
        compute="_compute_active_ticket_count"
    )

    _user_uniq = models.Constraint(
        "UNIQUE(user_id)",
        "Each Odoo user can only be linked to one technician profile.",
    )

    _max_tickets_positive = models.Constraint(
        "CHECK(max_concurrent_tickets > 0)",
        "Max concurrent tickets must be greater than zero.",
    )
    
    @api.depends("ticket_ids.state")
    def _compute_active_ticket_count(self):
        counts = {}
        if self.ids:
            rows = self.env["service.desk.ticket"]._read_group(
                domain=[
                    ("technician_id", "in", self.ids),
                    ("state", "not in", ("done", "cancelled")),
                ],
                groupby=["technician_id"],
                aggregates=["__count"],
            )
            counts = {tech.id: count for tech, count in rows}

        for tech in self:
            tech.active_ticket_count = counts.get(tech.id, 0)