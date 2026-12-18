from datetime import timedelta

from odoo import fields
from odoo.exceptions import UserError

from .common import ServiceDeskCase


class TestTicketWorkflow(ServiceDeskCase):
    def _create_ticket(self, **kwargs):
        vals = {
            "name": "Broken screen",
            "partner_id": self.customer.id,
            "device_id": self.device_laptop.id,
        }
        vals.update(kwargs)
        return self.env["service.desk.ticket"].create(vals)

    def test_sequence_and_priority_deadline(self):
        urgent = self._create_ticket(priority="3")
        low = self._create_ticket(priority="0")
        self.assertTrue(urgent.reference.startswith("TKT/"))
        self.assertTrue(urgent.deadline < low.deadline)

    def test_overdue_flag(self):
        past = fields.Datetime.now() - timedelta(hours=1)
        ticket = self._create_ticket(
            technician_id=self.tech_a.id,
            state="assigned",
            deadline=past,
        )
        self.assertTrue(ticket.is_overdue)
        ticket.action_start_repair()
        ticket.action_done()
        self.assertFalse(ticket.is_overdue)
        self.assertTrue(ticket.closed_date)

    def test_valid_workflow(self):
        ticket = self._create_ticket()
        ticket.write({"technician_id": self.tech_a.id, "state": "assigned"})
        ticket.action_start_repair()
        ticket.action_wait()
        ticket.action_start_repair()
        ticket.action_done()
        self.assertEqual(ticket.state, "done")

    def test_invalid_stage_jumps_and_reopen_blocked(self):
        ticket = self._create_ticket()
        with self.assertRaises(UserError):
            ticket.write({"state": "done"})
        with self.assertRaises(UserError):
            ticket.write({"state": "assigned"})  # missing technician

        ticket.write({"technician_id": self.tech_a.id, "state": "assigned"})
        ticket.action_start_repair()
        ticket.action_done()
        with self.assertRaises(UserError):
            ticket.write({"state": "in_repair"})