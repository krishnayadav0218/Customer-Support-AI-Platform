"""
EMAIL connector — polls an inbox via IMAP and forwards new mails to the
ingest API. Run this as a background job (cron / APScheduler / systemd timer)
every 1-2 minutes.

Setup:
  1. Use an app password (not your real password) — Gmail: Google Account ->
     Security -> App Passwords. Outlook: account security -> app passwords.
  2. Set these environment variables before running:
       EMAIL_HOST=imap.gmail.com
       EMAIL_USER=support@yourcompany.com
       EMAIL_PASS=your_app_password
       INGEST_URL=http://localhost:8000/tickets/ingest
  3. python connectors/email_connector.py
"""
import email
import imaplib
import os
from email.header import decode_header

import requests

EMAIL_HOST = os.environ.get("EMAIL_HOST", "imap.gmail.com")
EMAIL_USER = os.environ.get("EMAIL_USER")
EMAIL_PASS = os.environ.get("EMAIL_PASS")
INGEST_URL = os.environ.get("INGEST_URL", "http://localhost:8000/tickets/ingest")


def decode_str(s):
    if s is None:
        return ""
    parts = decode_header(s)
    return "".join(
        p.decode(enc or "utf-8", errors="ignore") if isinstance(p, bytes) else p
        for p, enc in parts
    )


def extract_body(msg):
    if msg.is_multipart():
        for part in msg.walk():
            if part.get_content_type() == "text/plain":
                return part.get_payload(decode=True).decode(errors="ignore")
        return ""
    return msg.get_payload(decode=True).decode(errors="ignore")


def fetch_unread_and_ingest():
    if not EMAIL_USER or not EMAIL_PASS:
        raise RuntimeError("Set EMAIL_USER and EMAIL_PASS environment variables first.")

    imap = imaplib.IMAP4_SSL(EMAIL_HOST)
    imap.login(EMAIL_USER, EMAIL_PASS)
    imap.select("INBOX")

    status, message_ids = imap.search(None, "UNSEEN")
    ids = message_ids[0].split()
    print(f"Found {len(ids)} unread emails")

    for mid in ids:
        _, data = imap.fetch(mid, "(RFC822)")
        msg = email.message_from_bytes(data[0][1])
        sender = decode_str(msg.get("From"))
        subject = decode_str(msg.get("Subject"))
        body = extract_body(msg).strip()
        message_id = msg.get("Message-ID", mid.decode())

        payload = {
            "source": "email",
            "external_id": message_id,
            "customer": sender,
            "text": f"{subject}\n\n{body}".strip(),
        }
        resp = requests.post(INGEST_URL, json=payload, timeout=10)
        print(f"Ingested email from {sender}: {resp.json().get('status')}")

        # mark as seen so it isn't re-ingested next poll
        imap.store(mid, "+FLAGS", "\\Seen")

    imap.logout()


if __name__ == "__main__":
    fetch_unread_and_ingest()
