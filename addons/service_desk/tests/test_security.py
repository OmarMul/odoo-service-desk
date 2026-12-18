from odoo.exceptions import AccessError

from .common import ServiceDeskCase


class TestSecurity(ServiceDeskCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.ticket_a = cls.env["service.desk.ticket"].create(
            {
                "name": "Tech A Ticket",
                "partner_id": cls.customer.id,
                "device_id": cls.device_laptop.id,
                "technician_id": cls.tech_a.id,
                "state": "assigned",
            }
        )
        cls.ticket_b = cls.env["service.desk.ticket"].create(
            {
                "name": "Tech B Ticket",
                "partner_id": cls.customer.id,
                "device_id": cls.device_laptop.id,
                "technician_id": cls.tech_b.id,
                "state": "assigned",
            }
        )

    def test_technician_sees_only_own_tickets(self):
        Ticket = self.env["service.desk.ticket"].with_user(self.user_tech_a)
        visible = Ticket.search([])
        self.assertIn(self.ticket_a, visible)
        self.assertNotIn(self.ticket_b, visible)

        with self.assertRaises(AccessError):
            self.ticket_b.with_user(self.user_tech_a).write({"name": "Forbidden"})

        with self.assertRaises(AccessError):
            Ticket.create(
                {
                    "name": "Tech cannot create",
                    "partner_id": self.customer.id,
                    "device_id": self.device_laptop.id,
                }
            )

    def test_customer_service_and_manager_access(self):
        created = (
            self.env["service.desk.ticket"]
            .with_user(self.user_cs)
            .create(
                {
                    "name": "CS Ticket",
                    "partner_id": self.customer.id,
                    "device_id": self.device_laptop.id,
                }
            )
        )
        self.assertTrue(created.exists())

        with self.assertRaises(AccessError):
            self.env["service.desk.device.category"].with_user(self.user_cs).create(
                {"name": "CS Cannot Create"}
            )

        mgr_cat = (
            self.env["service.desk.device.category"]
            .with_user(self.user_mgr)
            .create({"name": "Manager Category"})
        )
        self.assertTrue(mgr_cat.exists())

    def test_technician_report_access_and_menu(self):
        Report = self.env["service.desk.ticket.report"].with_user(self.user_tech_a)
        rows = Report.search([("ticket_id", "in", [self.ticket_a.id, self.ticket_b.id])])
        self.assertEqual(rows.mapped("ticket_id"), self.ticket_a)

        reporting_menu = self.env.ref("service_desk.menu_service_desk_reporting")
        tech_group = self.env.ref("service_desk.group_service_desk_technician")
        self.assertIn(tech_group, reporting_menu.group_ids)