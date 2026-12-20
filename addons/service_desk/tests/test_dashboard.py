from datetime import timedelta

from odoo import fields

from .common import ServiceDeskCase


class TestDashboard(ServiceDeskCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        Ticket = cls.env["service.desk.ticket"]
        now = fields.Datetime.now()

        cls.t_open_unassigned = Ticket.create(
            {
                "name": "Unassigned open",
                "partner_id": cls.customer.id,
                "device_id": cls.device_laptop.id,
                "state": "new",
                "deadline": now + timedelta(days=2),
            }
        )
        cls.t_overdue_a = Ticket.create(
            {
                "name": "Overdue tech A",
                "partner_id": cls.customer.id,
                "device_id": cls.device_laptop.id,
                "technician_id": cls.tech_a.id,
                "state": "in_repair",
                "deadline": now - timedelta(hours=3),
            }
        )
        cls.t_open_b = Ticket.create(
            {
                "name": "Open tech B",
                "partner_id": cls.customer.id,
                "device_id": cls.device_laptop.id,
                "technician_id": cls.tech_b.id,
                "state": "assigned",
                "deadline": now + timedelta(days=1),
            }
        )
        cls.t_done_a = Ticket.create(
            {
                "name": "Done tech A",
                "partner_id": cls.customer.id,
                "device_id": cls.device_laptop.id,
                "technician_id": cls.tech_a.id,
                "state": "done",
                "deadline": now - timedelta(days=1),
            }
        )

    def test_dashboard_counts_as_manager(self):
        Ticket = self.env["service.desk.ticket"].with_user(self.user_mgr)
        data = Ticket.get_dashboard_data()

        self.assertGreaterEqual(data["open_count"], 3)
        self.assertGreaterEqual(data["overdue_count"], 1)
        self.assertGreaterEqual(data["unassigned_count"], 1)
        self.assertGreaterEqual(data["done_count"], 1)

        by_id = {row["id"]: row for row in data["per_technician"]}
        self.assertEqual(by_id[self.tech_a.id]["open_count"], 1)
        self.assertEqual(by_id[self.tech_a.id]["overdue_count"], 1)
        self.assertEqual(by_id[self.tech_b.id]["open_count"], 1)
        self.assertEqual(by_id[self.tech_b.id]["overdue_count"], 0)

    def test_dashboard_respects_technician_record_rule(self):
        Ticket = self.env["service.desk.ticket"].with_user(self.user_tech_a)
        data = Ticket.get_dashboard_data()

        self.assertEqual(data["open_count"], 1)
        self.assertEqual(data["overdue_count"], 1)
        self.assertEqual(data["unassigned_count"], 0)
        self.assertEqual(data["done_count"], 1)
        self.assertEqual(
            [row["id"] for row in data["per_technician"]],
            [self.tech_a.id],
        )

    def test_grouped_compute_counts(self):
        self.tech_a.invalidate_recordset(["active_ticket_count"])
        self.assertEqual(self.tech_a.active_ticket_count, 1)
        self.device_laptop.invalidate_recordset(["ticket_count"])
        self.assertEqual(self.device_laptop.ticket_count, 4)
        self.customer.invalidate_recordset(["device_count", "ticket_count"])
        self.assertEqual(self.customer.device_count, 2)
        self.assertEqual(self.customer.ticket_count, 4)