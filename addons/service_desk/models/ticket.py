import logging
import os
from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools.translate import _

from ..services.assignment import TechnicianAssigner
from ..services.telegram_client import TelegramClient, TelegramClientError

_logger = logging.getLogger(__name__)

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

MAX_NOTIFY_RETRIES = 3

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
        index=True,
        ondelete="restrict",
    )
    device_id = fields.Many2one(
        "service.desk.device",
        string="Device",
        required=True,
        index=True,
        domain="[('partner_id', '=', partner_id)]",
        ondelete="restrict",
    )
    category_id = fields.Many2one(
        "service.desk.device.category",
        related="device_id.category_id",
        store=True,
        index=True,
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


    telegram_update_id = fields.Char(index=True, copy=False, readonly=True)
    telegram_chat_id = fields.Char(index=True, copy=False, readonly=True)
    notify_pending = fields.Boolean(default=False, copy=False)
    notify_retries = fields.Integer(default=0, copy=False)
    notify_last_error = fields.Char(copy=False, readonly=True)

    _telegram_update_uniq = models.Constraint(
        "UNIQUE(telegram_update_id)",
        "Duplicate Telegram update ID.",
    )
    _open_deadline_idx = models.Index(
        "(deadline) WHERE state NOT IN ('done', 'cancelled')"
    )
    _open_technician_idx = models.Index(
        "(technician_id) WHERE state NOT IN ('done', 'cancelled')"
    )
    _priority_id_idx = models.Index("(priority DESC, id DESC)")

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
        to_notify = self.env["service.desk.ticket"]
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
                    if "notify_pending" not in vals and (
                        vals.get("telegram_chat_id") or ticket.telegram_chat_id
                    ):
                        to_notify |= ticket
            if target == "done" and "closed_date" not in vals:
                vals = {**vals, "closed_date": fields.Datetime.now()}
        result = super().write(vals)
        if to_notify:
            to_notify.write(
                {
                    "notify_pending": True,
                    "notify_retries": 0,
                    "notify_last_error": False,
                }
            )
        return result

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


    @api.model
    def _get_telegram_bot_token(self):
        return(
            self.env["ir.config_parameter"].sudo().get_str("service_desk.telegram_bot_token") or os.environ.get("TELEGRAM_BOT_TOKEN", "")
        )

    @api.model
    def _cron_send_telegram_notifications(self,  max_retries=MAX_NOTIFY_RETRIES):
        token = self._get_telegram_bot_token()
        if not token:
            _logger.info("Skipping Telegram notifications: bot token not set.")
            return

        pending = self.search(
            [
                ("notify_pending", "=", True),
                ("telegram_chat_id", "!=", False),
                ("notify_retries", "<", max_retries),
            ],
            limit=50,
        )
        if not pending:
            return

        
        client = TelegramClient(token)
        state_labels = dict(self._fields["state"].selection)

        for ticket in pending:
            stage = state_labels.get(ticket.state, ticket.state)
            text = (
                f"Ticket {ticket.reference} ({ticket.name}) "
                f"is now: {stage}."
            )
            try:
                client.send_message(ticket.telegram_chat_id, text)
                ticket.write(
                    {
                        "notify_pending": False,
                        "notify_last_error": False,
                    }
                )
            except TelegramClientError as exc:
                retries = ticket.notify_retries + 1
                ticket.write(
                    {
                        "notify_retries": retries,
                        "notify_pending": retries < max_retries,
                        "notify_last_error": str(exc)[:250],
                    }
                )

    @api.model
    def get_dashboard_data(self):
        """Return live KPI counts and per-technician breakdown in 4 queries."""
        now = fields.Datetime.now()
        now_str = fields.Datetime.to_string(now)
        open_domain = [("state", "not in", ("done", "cancelled"))]
        overdue_domain = [
            ("state", "not in", ("done", "cancelled")),
            ("deadline", "!=", False),
            ("deadline", "<", now_str),
        ]

        state_rows = self._read_group(
            domain=[],
            groupby=["state"],
            aggregates=["__count"],
        )
        state_counts = {state: count for state, count in state_rows}
        open_count = sum(
            count
            for state, count in state_counts.items()
            if state not in ("done", "cancelled")
        )
        done_count = state_counts.get("done", 0)
        overdue_count = self.search_count(overdue_domain)

        tech_open_rows = self._read_group(
            domain=open_domain,
            groupby=["technician_id"],
            aggregates=["__count"],
        )
        tech_overdue_rows = self._read_group(
            domain=overdue_domain,
            groupby=["technician_id"],
            aggregates=["__count"],
        )
        overdue_map = {
            (tech.id if tech else False): count
            for tech, count in tech_overdue_rows
        }

        unassigned_count = 0
        per_technician = []
        for tech, count in tech_open_rows:
            if not tech:
                unassigned_count = count
                continue
            per_technician.append(
                {
                    "id": tech.id,
                    "name": tech.name,
                    "open_count": count,
                    "overdue_count": overdue_map.get(tech.id, 0),
                }
            )
        per_technician.sort(
            key=lambda r: (-r["overdue_count"], -r["open_count"], r["name"])
        )

        return {
            "now": now_str,
            "open_count": open_count,
            "overdue_count": overdue_count,
            "unassigned_count": unassigned_count,
            "done_count": done_count,
            "per_technician": per_technician,
        }