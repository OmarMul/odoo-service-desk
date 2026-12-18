import hmac
import os

from psycopg2 import IntegrityError

from odoo import http
from odoo.http import request


class TelegramWebhookController(http.Controller):
    def _expected_secret(self):
        return (
            request.env["ir.config_parameter"]
            .sudo()
            .get_str("service_desk.telegram_webhook_secret")
            or os.environ.get("TELEGRAM_WEBHOOK_SECRET", "")
        )

    def _is_authorized(self):
        expected = self._expected_secret()
        received = request.httprequest.headers.get(
            "X-Telegram-Bot-Api-Secret-Token", ""
        )
        if not expected or not received:
            return False
        return hmac.compare_digest(received, expected)

    def _find_or_create_partner(self, chat_id, sender):
        Partner = request.env["res.partner"].sudo()
        ref = f"tg:{chat_id}"
        partner = Partner.search([("ref", "=", ref)], limit=1)
        if partner:
            return partner

        full_name = " ".join(
            part for part in [sender.get("first_name"), sender.get("last_name")] if part
        ).strip()
        name = full_name or sender.get("username") or f"Telegram User {chat_id}"
        return Partner.create({"name": name, "ref": ref})

    def _find_or_create_device(self, partner, update_id):
        Device = request.env["service.desk.device"].sudo()
        device = Device.search([("partner_id", "=", partner.id)], limit=1)
        if device:
            return device

        Category = request.env["service.desk.device.category"].sudo()
        category = Category.search([], limit=1)
        if not category:
            category = Category.create({"name": "General"})

        return Device.create(
            {
                "name": f"{partner.name} Device",
                "serial_number": f"TG-{partner.id}-{update_id}",
                "category_id": category.id,
                "partner_id": partner.id,
            }
        )

    @http.route(
        "/service_desk/telegram/webhook",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def telegram_webhook(self, **kwargs):
        if not self._is_authorized():
            return request.make_json_response({"error": "Forbidden"}, status=403)

        try:
            payload = request.get_json_data()
        except ValueError:
            return request.make_json_response({"error": "Invalid JSON"}, status=400)

        if not isinstance(payload, dict) or "update_id" not in payload:
            return request.make_json_response(
                {"error": "Missing update_id"}, status=400
            )

        update_id = str(payload["update_id"])
        message = payload.get("message") or {}
        text = (message.get("text") or "").strip()
        chat_id = (message.get("chat") or {}).get("id")

        if not text or chat_id is None:
            return request.make_json_response({"ok": True, "ignored": True}, status=200)

        Ticket = request.env["service.desk.ticket"].sudo()
        existing = Ticket.search([("telegram_update_id", "=", update_id)], limit=1)
        if existing:
            return request.make_json_response(
                {
                    "ok": True,
                    "duplicate": True,
                    "ticket_id": existing.id,
                    "reference": existing.reference,
                },
                status=200,
            )

        sender = message.get("from") or {}
        partner = self._find_or_create_partner(chat_id, sender)
        device = self._find_or_create_device(partner, update_id)
        subject = text.splitlines()[0][:120]

        try:
            with request.env.cr.savepoint():
                ticket = Ticket.create(
                    {
                        "name": subject,
                        "description": text,
                        "partner_id": partner.id,
                        "device_id": device.id,
                        "telegram_update_id": update_id,
                        "telegram_chat_id": str(chat_id),
                        "notify_pending": True,
                    }
                )
        except IntegrityError:
            existing = Ticket.search([("telegram_update_id", "=", update_id)], limit=1)
            if existing:
                return request.make_json_response(
                    {
                        "ok": True,
                        "duplicate": True,
                        "ticket_id": existing.id,
                        "reference": existing.reference,
                    },
                    status=200,
                )
            raise
        return request.make_json_response(
            {
                "ok": True,
                "ticket_id": ticket.id,
                "reference": ticket.reference,
            },
            status=200,
        )