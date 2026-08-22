"""
ZENDESK connector — if support tickets already live in Zendesk (or
Freshdesk, Intercom — same pattern, different API), poll for new/updated
tickets and forward them into your own classification pipeline. Run this
on a schedule (every 1-5 minutes) via cron or APScheduler.

Setup:
  1. Get an API token: Zendesk Admin Center -> Apps and integrations ->
     APIs -> Zendesk API -> add API token.
  2. Set environment variables:
       ZENDESK_SUBDOMAIN=yourcompany     (from yourcompany.zendesk.com)
       ZENDESK_EMAIL=you@yourcompany.com
       ZENDESK_API_TOKEN=your_token
       INGEST_URL=http://localhost:8000/tickets/ingest
  3. python connectors/zendesk_connector.py
"""
import os

import requests

SUBDOMAIN = os.environ.get("ZENDESK_SUBDOMAIN")
EMAIL = os.environ.get("ZENDESK_EMAIL")
API_TOKEN = os.environ.get("ZENDESK_API_TOKEN")
INGEST_URL = os.environ.get("INGEST_URL", "http://localhost:8000/tickets/ingest")


def fetch_recent_tickets_and_ingest():
    if not (SUBDOMAIN and EMAIL and API_TOKEN):
        raise RuntimeError("Set ZENDESK_SUBDOMAIN, ZENDESK_EMAIL, ZENDESK_API_TOKEN first.")

    url = f"https://{SUBDOMAIN}.zendesk.com/api/v2/tickets.json?sort_by=created_at&sort_order=desc"
    auth = (f"{EMAIL}/token", API_TOKEN)

    resp = requests.get(url, auth=auth, timeout=15)
    resp.raise_for_status()
    tickets = resp.json().get("tickets", [])
    print(f"Fetched {len(tickets)} tickets from Zendesk")

    for t in tickets:
        payload = {
            "source": "zendesk",
            "external_id": str(t["id"]),
            "customer": t.get("raw_subject") and t.get("submitter_id") or f"Zendesk user {t.get('requester_id')}",
            "text": (t.get("subject") or "") + "\n\n" + (t.get("description") or ""),
        }
        r = requests.post(INGEST_URL, json=payload, timeout=10)
        print(f"Ingested Zendesk ticket #{t['id']}: {r.json().get('status')}")


if __name__ == "__main__":
    fetch_recent_tickets_and_ingest()
