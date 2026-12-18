from odoo import fields, models, tools


class TicketReport(models.Model):
    _name = "service.desk.ticket.report"
    _description = "Service Desk Ticket Analytics"
    _auto = False

    ticket_id = fields.Many2one("service.desk.ticket", readonly=True)
    partner_id = fields.Many2one("res.partner", string="Customer", readonly=True)
    technician_id = fields.Many2one(
        "service.desk.technician", string="Technician", readonly=True
    )
    category_id = fields.Many2one(
        "service.desk.device.category", string="Category", readonly=True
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
        readonly=True,
    )
    priority = fields.Selection(
        [
            ("0", "Low"),
            ("1", "Normal"),
            ("2", "High"),
            ("3", "Urgent"),
        ],
        readonly=True,
    )
    create_date = fields.Datetime(string="Created On", readonly=True)
    closed_date = fields.Datetime(string="Closed On", readonly=True)
    ticket_count = fields.Integer(string="Tickets", aggregator="sum", readonly=True)
    repair_hours = fields.Float(
        string="Avg Repair Time (Hours)", aggregator="avg", readonly=True
    )
    overdue_rate = fields.Float(
        string="Overdue Rate (%)", aggregator="avg", readonly=True
    )

    def init(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            f"""
            CREATE OR REPLACE VIEW {self._table} AS (
                SELECT
                    t.id AS id,
                    t.id AS ticket_id,
                    t.partner_id AS partner_id,
                    t.technician_id AS technician_id,
                    t.category_id AS category_id,
                    t.state AS state,
                    t.priority AS priority,
                    t.create_date AS create_date,
                    t.closed_date AS closed_date,
                    1 AS ticket_count,
                    CASE
                        WHEN t.closed_date IS NOT NULL THEN
                            GREATEST(EXTRACT(EPOCH FROM (t.closed_date - t.create_date)) / 3600.0, 0.0)
                        ELSE NULL
                    END AS repair_hours,
                    CASE
                        WHEN t.deadline IS NOT NULL
                         AND t.deadline < (NOW() AT TIME ZONE 'UTC')
                         AND t.state NOT IN ('done', 'cancelled')
                        THEN 100.0
                        ELSE 0.0
                    END AS overdue_rate
                FROM service_desk_ticket t
            )
            """
        )