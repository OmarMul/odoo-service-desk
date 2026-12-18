import json
from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import HttpCase, tagged

from ..services.telegram_client import TelegramClientError
from .common import ServiceDeskCase


@tagged("post_install", "-at_install")
class TestTelegramWebhook(HttpCase):
    def setUp(self):
        super().setUp()
        self.secret = "test-webhook-secret"
        self.env["ir.config_parameter"].sudo().set_str(
            "service_desk.telegram_webhook_secret", self.secret
        )
        self.authenticate(None, None)
    def _post_update(self, payload, secret=None):
        headers = {"Content-Type": "application/json"}
        if secret is not None:
            headers["X-Telegram-Bot-Api-Secret-Token"] = secret
        return self.url_open(
            "/service_desk/telegram/webhook",
            data=json.dumps(payload),
            headers=headers,
        )

    def test_wrong_or_missing_secret_is_rejected(self):
        payload = {
            "update_id": 90001,
            "message": {
                "chat": {"id": 12345},
                "from": {"first_name": "Omar"},
                "text": "Printer won't turn on",
            },
        }
        res_missing = self._post_update(payload)
        self.assertEqual(res_missing.status_code, 403)

        res_wrong = self._post_update(payload, secret="wrong-secret")
        self.assertEqual(res_wrong.status_code, 403)

        count = self.env["service.desk.ticket"].search_count(
            [("telegram_update_id", "=", "90001")]
        )
        self.assertEqual(count, 0)

    def test_telegram_update_is_idempotent(self):
        payload = {
            "update_id": 90002,
            "message": {
                "chat": {"id": 777888},
                "from": {"first_name": "Sara", "last_name": "Ali"},
                "text": "Laptop keyboard broken\nSpace key does not respond",
            },
        }
        first = self._post_update(payload, secret=self.secret)
        self.assertEqual(first.status_code, 200)
        first_body = first.json()
        self.assertTrue(first_body["ok"])
        self.assertFalse(first_body.get("duplicate"))

        # Repeat exact same update_id -> must not create a second ticket
        second = self._post_update(payload, secret=self.secret)
        self.assertEqual(second.status_code, 200)
        second_body = second.json()
        self.assertTrue(second_body.get("duplicate"))
        self.assertEqual(second_body["ticket_id"], first_body["ticket_id"])

        tickets = self.env["service.desk.ticket"].search(
            [("telegram_update_id", "=", "90002")]
        )
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets.name, "Laptop keyboard broken")
        self.assertTrue(tickets.notify_pending)

    def test_concurrent_duplicate_handles_integrity_error(self):
        payload = {
            "update_id": 90003,
            "message": {
                "chat": {"id": 888999},
                "from": {"first_name": "Nadia"},
                "text": "Monitor has dead pixels",
            },
        }
        first = self._post_update(payload, secret=self.secret)
        self.assertEqual(first.status_code, 200)
        first_body = first.json()

        TicketModel = type(self.env["service.desk.ticket"])
        real_search = TicketModel.search
        skipped_once = {"done": False}

        def race_search(records, domain, *args, **kwargs):
            if (
                not skipped_once["done"]
                and domain == [("telegram_update_id", "=", "90003")]
            ):
                skipped_once["done"] = True
                return records.browse()
            return real_search(records, domain, *args, **kwargs)

        with patch.object(TicketModel, "search", race_search):
            res = self._post_update(payload, secret=self.secret)

        self.assertTrue(skipped_once["done"])
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["ok"])
        self.assertTrue(body.get("duplicate"))
        self.assertEqual(body["ticket_id"], first_body["ticket_id"])


class TestNotificationCronAndReport(ServiceDeskCase):
    def test_stage_change_requeues_telegram_notification(self):
        tg_ticket = self.env["service.desk.ticket"].create(
            {
                "name": "Telegram stage update",
                "partner_id": self.customer.id,
                "device_id": self.device_laptop.id,
                "telegram_chat_id": "555222",
                "notify_pending": False,
                "notify_retries": 2,
                "notify_last_error": "previous timeout",
            }
        )
        local_ticket = self.env["service.desk.ticket"].create(
            {
                "name": "Local ticket",
                "partner_id": self.customer.id,
                "device_id": self.device_laptop.id,
                "notify_pending": False,
            }
        )

        tg_ticket.write({"technician_id": self.tech_a.id, "state": "assigned"})
        self.assertTrue(tg_ticket.notify_pending)
        self.assertEqual(tg_ticket.notify_retries, 0)
        self.assertFalse(tg_ticket.notify_last_error)

        # Writing the same state must not re-queue.
        tg_ticket.write({"notify_pending": False})
        tg_ticket.write({"state": "assigned"})
        self.assertFalse(tg_ticket.notify_pending)

        # Tickets without a Telegram chat ID must not be queued.
        local_ticket.write({"technician_id": self.tech_a.id, "state": "assigned"})
        self.assertFalse(local_ticket.notify_pending)

    def test_cron_retries_then_succeeds(self):
        self.env["ir.config_parameter"].sudo().set_str(
            "service_desk.telegram_bot_token", "dummy-token"
        )
        ticket = self.env["service.desk.ticket"].create(
            {
                "name": "Telegram cron test",
                "partner_id": self.customer.id,
                "device_id": self.device_laptop.id,
                "telegram_chat_id": "555111",
                "notify_pending": True,
            }
        )

        with patch(
            "odoo.addons.service_desk.models.ticket.TelegramClient.send_message",
            side_effect=TelegramClientError("timeout"),
        ):
            self.env["service.desk.ticket"]._cron_send_telegram_notifications()

        self.assertTrue(ticket.notify_pending)
        self.assertEqual(ticket.notify_retries, 1)
        self.assertIn("timeout", ticket.notify_last_error)

        with patch(
            "odoo.addons.service_desk.models.ticket.TelegramClient.send_message",
            return_value={"ok": True},
        ) as mock_send:
            self.env["service.desk.ticket"]._cron_send_telegram_notifications()

        mock_send.assert_called_once()
        self.assertFalse(ticket.notify_pending)
        self.assertFalse(ticket.notify_last_error)

    def test_sql_report_matches_manual_calculation(self):
        now = fields.Datetime.now()
        # 1 overdue open ticket + 1 closed ticket (2 hours repair time) for tech_a
        t1 = self.env["service.desk.ticket"].create(
            {
                "name": "Report overdue",
                "partner_id": self.customer.id,
                "device_id": self.device_laptop.id,
                "technician_id": self.tech_a.id,
                "state": "assigned",
                "deadline": now - timedelta(hours=3),
            }
        )
        t2 = self.env["service.desk.ticket"].create(
            {
                "name": "Report closed",
                "partner_id": self.customer.id,
                "device_id": self.device_laptop.id,
                "technician_id": self.tech_a.id,
                "state": "done",
                "deadline": now + timedelta(days=1),
            }
        )
        # Set closed_date = create_date + 2 hours via SQL so repair_hours = 2.0
        self.env.cr.execute(
            "UPDATE service_desk_ticket SET closed_date = create_date + INTERVAL '2 hours' WHERE id = %s",
            (t2.id,),
        )
        self.env.invalidate_all()

        rows = self.env["service.desk.ticket.report"]._read_group(
            domain=[("ticket_id", "in", [t1.id, t2.id])],
            groupby=["technician_id"],
            aggregates=["ticket_count:sum", "repair_hours:avg", "overdue_rate:avg"],
        )
        self.assertEqual(len(rows), 1)
        _tech, count_sum, avg_hours, overdue_pct = rows[0]
        self.assertEqual(count_sum, 2)
        self.assertAlmostEqual(avg_hours, 2.0, places=2)
        self.assertAlmostEqual(overdue_pct, 50.0, places=2)