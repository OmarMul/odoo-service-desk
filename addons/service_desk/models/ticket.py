from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _

from ..services.assignment import TechnicianAssigner

ALLOWED_TRANSITIONS = {
    "new": {"assigned", "cancelled"},
    "assigned": {"in_repair", "waiting", "cancelled"},
    "in_repair": {"waiting", "done", "cancelled"},
    "waiting": {"in_repair", "done", "cancelled"},
    "done": set(),
    "cancelled": set(),
}

PRIORITY_SLA_HOURS = {
    "0": 168,  # Low: 7 days
    "1": 72,   # Normal: 3 days
    "2": 24,   # High: 1 day
    "3": 4,    # Urgent: 4 hours
}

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
    closed_date = fields.Datetime(readonly=True, copy=False)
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

    @api.onchange("priority")
    def _onchange_priority(self):
        hours = PRIORITY_SLA_HOURS.get(self.priority or "1", 72)
        self.deadline = fields.Datetime.now() + timedelta(hours=hours)


    @api.model_create_multi
    def create(self, vals_list):
        now = fields.Datetime.now()
        for vals in vals_list:
            if vals.get("reference", "New") == "New":
                vals["reference"] = (
                    self.env["ir.sequence"].next_by_code("service.desk.ticket")
                    or "New"
                )

            if not vals.get("deadline"):
                hours = PRIORITY_SLA_HOURS.get(vals.get("priority", "1"), 72)
                vals["deadline"] = now + timedelta(hours=hours)
            if vals.get("state") == "done" and not vals.get("closed_date"):
                vals["closed_date"] = now


        return super().create(vals_list)

    def write(self, vals):
        if "state" in vals:
            target = vals["state"]
            for ticket in self:
                if target != ticket.state:
                    allowed = ALLOWED_TRANSITIONS.get(ticket.state, set())
                    if target not in allowed:
                        raise UserError(
                            _("Cannot move ticket %s from '%s' to '%s'.")
                            % (ticket.reference, ticket.state, target)
                        )
                    if target == "assigned" and not (
                        vals.get("technician_id") or ticket.technician_id
                    ):
                        raise UserError(
                            _("Assign a technician before moving %s to Assigned.")
                            % ticket.reference
                        )
            if target == "done" and "closed_date" not in vals:
                vals = {**vals, "closed_date": fields.Datetime.now()}
        return super().write(vals)

    def action_assign_technician(self):
        assigner = TechnicianAssigner(self.env)
        for ticket in self:
            assigner.assign(ticket)

    def action_start_repair(self):
        self.write({"state": "in_repair"})

    def action_wait(self):
        self.write({"state": "waiting"})

    def action_done(self):
        self.write({"state": "done"})

    def action_cancel(self):
        self.write({"state": "cancelled"})