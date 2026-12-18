from odoo.exceptions import UserError

from .common import ServiceDeskCase


class TestAssignment(ServiceDeskCase):
    def _create_ticket(self, device=None):
        device = device or self.device_laptop
        return self.env["service.desk.ticket"].create(
            {
                "name": "Assignment test",
                "partner_id": self.customer.id,
                "device_id": device.id,
            }
        )

    def test_assign_by_skill_and_lowest_load(self):
        # Give tech_a one open ticket -> tech_b (0 open, skilled via parent) should win
        self.env["service.desk.ticket"].create(
            {
                "name": "Existing",
                "partner_id": self.customer.id,
                "device_id": self.device_laptop.id,
                "technician_id": self.tech_a.id,
                "state": "assigned",
            }
        )
        ticket = self._create_ticket()
        ticket.action_assign_technician()
        self.assertEqual(ticket.technician_id, self.tech_b)
        self.assertEqual(ticket.state, "assigned")

    def test_equal_load_tie_breaker(self):
        ticket = self._create_ticket()
        ticket.action_assign_technician()
        expected = self.tech_a if self.tech_a.id < self.tech_b.id else self.tech_b
        self.assertEqual(ticket.technician_id, expected)

    def test_no_skilled_or_free_technician_raises(self):
        # No technician has printer skill
        printer_ticket = self._create_ticket(device=self.device_printer)
        with self.assertRaises(UserError):
            printer_ticket.action_assign_technician()

        # Fill both tech_a and tech_b to max_concurrent_tickets=2
        for tech in (self.tech_a, self.tech_b):
            for i in range(2):
                self.env["service.desk.ticket"].create(
                    {
                        "name": f"Load {i}",
                        "partner_id": self.customer.id,
                        "device_id": self.device_laptop.id,
                        "technician_id": tech.id,
                        "state": "assigned",
                    }
                )
        overflow = self._create_ticket()
        with self.assertRaises(UserError):
            overflow.action_assign_technician()