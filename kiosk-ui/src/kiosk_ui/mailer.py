"""Email from the kiosk: "Call the receptionist" sends the receptionist a message from the application.

The receptionist (name, address) is set on the admin dashboard. Email needs a mailbox to send from: its SMTP login is
read from ``kiosk-ui/.env`` (git-ignored, never on GitHub), for example a Gmail account with an app password::

    SMTP_HOST=smtp.gmail.com
    SMTP_PORT=587
    SMTP_USER=the-sending-account@gmail.com
    SMTP_PASSWORD=its-16-letter-app-password
    SMTP_FROM_NAME=8th Floor AI Receptionist

Sending runs on a background thread, so the visitor never waits for the mail server. Every attempt is one line of
``data/admin/mail.jsonl`` (sent / not sent and why), which the admin dashboard lists: with no mailbox set up yet,
nothing is lost, the office still sees every call there.
"""

from __future__ import annotations

import json
import os
import smtplib
import threading
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from email.utils import formataddr
from pathlib import Path

KEYS = ("SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM_NAME")
TIMEOUT_S = 15


def read_env(path: Path) -> dict[str, str]:
    """KEY=value lines of a .env file (quotes stripped), then the process environment on top."""
    out: dict[str, str] = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                out[key.strip()] = value.strip().strip('"').strip("'")
    out.update({k: os.environ[k] for k in KEYS if os.environ.get(k)})
    return out


class Mailer:
    def __init__(self, env_file: Path, log_file: Path, send=None) -> None:
        self.env_file, self.log_file = env_file, log_file
        self._send = send or self._smtp  # tests pass a fake
        self._lock = threading.Lock()

    def account(self) -> dict[str, str]:
        return read_env(self.env_file)

    def ready(self) -> bool:
        env = self.account()
        return bool(env.get("SMTP_HOST") and env.get("SMTP_USER") and env.get("SMTP_PASSWORD"))

    def send_later(self, to_name: str, to_email: str, subject: str, body: str, kind: str) -> str:
        """Queue one email; returns its id. The outcome goes to the mail log."""
        mid = uuid.uuid4().hex[:10]
        threading.Thread(target=self._deliver, args=(mid, to_name, to_email, subject, body, kind), daemon=True).start()
        return mid

    def _deliver(self, mid, to_name, to_email, subject, body, kind) -> None:
        record = {"id": mid, "at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind,
                  "to": to_email, "to_name": to_name, "subject": subject, "body": body}
        if not self.ready():
            record.update(status="not_sent", detail="No mailbox to send from yet: add the SMTP login to kiosk-ui/.env.")
        else:
            try:
                self._send(self.account(), to_name, to_email, subject, body)
                record.update(status="sent", detail="")
            except Exception as exc:  # noqa: BLE001 - any mail-server problem is reported, never raised at a visitor
                record.update(status="failed", detail=f"{type(exc).__name__}: {exc}"[:300])
        with self._lock:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    def recent(self, limit: int = 50) -> list[dict]:
        if not self.log_file.exists():
            return []
        lines = self.log_file.read_text(encoding="utf-8").splitlines()[-limit:]
        return [json.loads(line) for line in reversed(lines) if line.strip()]

    @staticmethod
    def _smtp(env: dict[str, str], to_name: str, to_email: str, subject: str, body: str) -> None:
        msg = EmailMessage()
        msg["From"] = formataddr((env.get("SMTP_FROM_NAME") or "8th Floor AI Receptionist", env["SMTP_USER"]))
        msg["To"] = formataddr((to_name, to_email))
        msg["Subject"] = subject
        msg.set_content(body)
        port = int(env.get("SMTP_PORT") or 587)
        if port == 465:
            with smtplib.SMTP_SSL(env["SMTP_HOST"], port, timeout=TIMEOUT_S) as s:
                s.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(env["SMTP_HOST"], port, timeout=TIMEOUT_S) as s:
                s.starttls()
                s.login(env["SMTP_USER"], env["SMTP_PASSWORD"])
                s.send_message(msg)
