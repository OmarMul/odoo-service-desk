from odoo.exceptions import UserError
from odoo.tools.translate import _


class TechnicianAssigner:
    """Assigns a ticket to the least-loaded active technician with matching skills."""

    def __init__(self, env):
        self.env = env

    def _category_ancestor_ids(self, category):
        if not category:
            return []
        
        ids = [int(part) for part in (category.parent_path or "").split("/") if part]

        return ids or [category.id]


    def _open_workload_map(self, technicians):
        if not technicians:
            return {}

        rows = self.env["service.desk.ticket"]._read_group(
            domain=[
                ("technician_id", "in", technicians.ids),
                ("state", "not in", ("done", "cancelled")),
            ],
            groupby=["technician_id"],
            aggregates=["__count"],
        )
        return {tech.id: count for tech, count in rows}

    
    def select_technician(self, category):
        ancestor_ids = self._category_ancestor_ids(category)
        if not ancestor_ids:
            raise UserError(_("Ticket has no device category for skill matching."))

        candidates = self.env["service.desk.technician"].search(
            [
                ("active", "=", True),
                ("skill_category_ids", "in", ancestor_ids),
            ]
        )

        if not candidates:
            raise UserError(
                _("No active technician has skills for category '%s'.")
                % category.complete_name
            )
        
        workload = self._open_workload_map(candidates)
        eligible = [
            tech for tech in candidates if workload.get(tech.id, 0) < tech.max_concurrent_tickets
        ]
        if not eligible:
            raise UserError(
                _("All skilled technicians for '%s' are at full capacity.")
                % category.complete_name
            )
        return min(eligible, key=lambda t: (workload.get(t.id, 0), t.id))

    def assign(self, ticket):
        ticket.ensure_one()
        if ticket.state in ("done", "cancelled"):
            raise UserError(
                _("Cannot assign a technician to closed or cancelled ticket %s.")
                % ticket.reference
            )

        technician = self.select_technician(ticket.category_id)
        vals = {"technician_id": technician.id}
        if ticket.state == "new":
            vals["state"] = "assigned"
        ticket.write(vals)
        return technician