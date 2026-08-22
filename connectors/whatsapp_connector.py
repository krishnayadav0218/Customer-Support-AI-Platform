"""
WHATSAPP connector — a webhook endpoint for WhatsApp Business API
(Meta Cloud API). WhatsApp is push-based like chat: Meta calls your webhook
whenever a customer sends a message.

Setup:
  1. Create a Meta developer app, add the WhatsApp product, and register
     this URL as your webhook: https://yourapi.com/whatsapp/webhook
  2. Set environment variables:
       WHATSAPP_VERIFY_TOKEN=some_secret_you_choose
       INGEST_URL=http://localhost:8000/tickets/ingest
  3. To wire into main.py:
       from connectors.whatsapp_connector import router as whatsapp_router
       app.include_router(whatsapp_router)
"""
import os

import requests
from fastapi import APIRouter, Request, Response

INGEST_URL = os.environ.get("INGEST_URL", "http://localhost:8000/tickets/ingest")
VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "change-me")

router = APIRouter()


@router.get("/whatsapp/webhook")
def verify_webhook(request: Request):
    """Meta calls this once, during setup, to confirm you own the endpoint."""
    params = request.query_params
    if params.get("hub.verify_token") == VERIFY_TOKEN:
        return Response(content=params.get("hub.challenge", ""), media_type="text/plain")
    return Response(status_code=403)


@router.post("/whatsapp/webhook")
async def receive_whatsapp_message(request: Request):
    body = await request.json()
    try:
        entry = body["entry"][0]["changes"][0]["value"]
        messages = entry.get("messages", [])
    except (KeyError, IndexError):
        return {"status": "ignored"}  # status updates, not actual messages

    results = []
    for msg in messages:
        if msg.get("type") != "text":
            continue
        sender_phone = msg["from"]
        text = msg["text"]["body"]
        message_id = msg["id"]

        payload = {
            "source": "whatsapp",
            "external_id": message_id,
            "customer": sender_phone,
            "text": text,
        }
        resp = requests.post(INGEST_URL, json=payload, timeout=10)
        results.append(resp.json())

    return {"status": "processed", "results": results}
