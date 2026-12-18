from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class ServiceDeskCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cat_root = cls.env["service.desk.device.category"].create(
            {"name": "Test Electronics"}
        )
        cls.cat_laptop = cls.env["service.desk.device.category"].create(
            {"name": "Test Laptops", "parent_id": cls.cat_root.id}
        )
        cls.cat_printer = cls.env["service.desk.device.category"].create(
            {"name": "Test Printers"}
        )

        cls.customer = cls.env["res.partner"].create(
            {"name": "Test Customer", "email": "test@example.com"}
        )
        cls.device_laptop = cls.env["service.desk.device"].create(
            {
                "name": "Test Laptop",
                "serial_number": "TEST-SN-001",
                "category_id": cls.cat_laptop.id,
                "partner_id": cls.customer.id,
            }
        )
        cls.device_printer = cls.env["service.desk.device"].create(
            {
                "name": "Test Printer",
                "serial_number": "TEST-SN-002",
                "category_id": cls.cat_printer.id,
                "partner_id": cls.customer.id,
            }
        )

        group_cs = cls.env.ref("service_desk.group_service_desk_customer_service")
        group_tech = cls.env.ref("service_desk.group_service_desk_technician")
        group_mgr = cls.env.ref("service_desk.group_service_desk_manager")

        cls.user_cs = cls.env["res.users"].create(
            {
                "name": "CS User",
                "login": "test_cs_user",
                "group_ids": [(6, 0, [group_cs.id])],
            }
        )
        cls.user_tech_a = cls.env["res.users"].create(
            {
                "name": "Tech A",
                "login": "test_tech_a",
                "group_ids": [(6, 0, [group_tech.id])],
            }
        )
        cls.user_tech_b = cls.env["res.users"].create(
            {
                "name": "Tech B",
                "login": "test_tech_b",
                "group_ids": [(6, 0, [group_tech.id])],
            }
        )
        cls.user_mgr = cls.env["res.users"].create(
            {
                "name": "Manager User",
                "login": "test_mgr_user",
                "group_ids": [(6, 0, [group_mgr.id])],
            }
        )

        cls.tech_a = cls.env["service.desk.technician"].create(
            {
                "name": "Tech A",
                "user_id": cls.user_tech_a.id,
                "skill_category_ids": [(6, 0, [cls.cat_laptop.id])],
                "max_concurrent_tickets": 2,
            }
        )
        cls.tech_b = cls.env["service.desk.technician"].create(
            {
                "name": "Tech B",
                "user_id": cls.user_tech_b.id,
                "skill_category_ids": [(6, 0, [cls.cat_root.id])],
                "max_concurrent_tickets": 2,
            }
        )