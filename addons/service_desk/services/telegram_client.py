import requests



class TelegramClientError(RuntimeError):
    """Raised when sending a message to the Telegram Bot API fails."""


class TelegramClient:
    """Thin HTTP client for Telegram Bot API calls with a strict timeout."""


    BASE_URL = "https://api.telegram.org"

    def __init__(self, bot_token, timeout=5):
        self.bot_token = bot_token
        self.timeout = timeout

    def send_message(self, chat_id, text):
        if not self.bot_token:
            raise TelegramClientError("Telegram bot token is not configured.")

        url = f"{self.BASE_URL}/bot{self.bot_token}/sendMessage"

        try:
            response = requests.post(
                url,
                json={"chat_id": str(chat_id), "text": text},
                timeout=self.timeout,
            )
            response.raise_for_status()
            payload = response.json()
        
        except requests.RequestException as exc:
            raise TelegramClientError(f"Telegram HTTP error: {exc}") from exc
        except ValueError as exc:
            raise TelegramClientError("Invalid JSON returned by Telegram.") from exc

        if not payload.get("ok"):
            raise TelegramClientError(
                payload.get("description") or "Telegram API returned ok=false."
            )
        return payload