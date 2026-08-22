"""
CHAT WIDGET connector — a webhook endpoint your website's chat widget calls
directly the moment a customer sends a message. Unlike email (polling),
chat is push-based: mount this router into main.py and point your widget's
frontend JS at POST /chat/webhook.

Setup on the frontend chat widget side:
  fetch("https://yourapi.com/chat/webhook", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      session_id: "chat_abc123",
      customer_name: "Aarav Mehta",
      message: "My order was cancelled but money got deducted"
    })
  })

To wire this into the main app, add to main.py:
    from connectors.chat_webhook import router as chat_router
    app.include_router(chat_router)
"""
import os

import requests
from fastapi import APIRouter
from pydantic import BaseModel

INGEST_URL = os.environ.get("INGEST_URL", "http://localhost:8000/tickets/ingest")

router = APIRouter()


class ChatMessage(BaseModel):
    session_id: str
    customer_name: str
    message: str


@router.post("/chat/webhook")
def receive_chat_message(payload: ChatMessage):
    ingest_payload = {
        "source": "chat",
        "external_id": payload.session_id,
        "customer": payload.customer_name,
        "text": payload.message,
    }
    resp = requests.post(INGEST_URL, json=ingest_payload, timeout=10)
    return resp.json()
