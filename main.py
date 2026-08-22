"""
Unified ticket ingestion backend.
Every source (email, chat widget, Zendesk, WhatsApp, ...) normalizes its
message into the same IngestRequest shape and POSTs it to /tickets/ingest.
The backend classifies it and stores it — the source doesn't need to know
anything about categories, priority, or SLA logic.

Run locally:
    uvicorn main:app --reload --port 8000

Swap SQLite -> Postgres by setting an environment variable:
    export DATABASE_URL="postgresql://user:pass@host:5432/supportdb"
"""
import os
import random
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlmodel import SQLModel, Field, create_engine, Session, select

from classifier import run_classifier

AGENTS = ["Ritu Sharma", "Amit Desai", "Fatima Sheikh", "Dev Patel", "Lakshmi Narayan"]

DATABASE_URL = os.environ.get("DATABASE_URL", "sqlite:///./tickets.db")
# Render (and some other hosts) hand out URLs starting with "postgres://",
# but SQLAlchemy 2.x only accepts the "postgresql://" scheme.
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
engine = create_engine(DATABASE_URL, echo=False)

app = FastAPI(title="Support Ops Ingest API")

# Allows the React dashboard (running on a different origin — claude.ai
# artifacts, localhost, or your own deployed frontend) to call this API
# directly from the browser. Tighten allow_origins to your real frontend
# domain once you have one, instead of "*".
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Push-based sources mount their webhook routes directly onto this app.
# Poll-based sources (email, Zendesk) run as separate scheduled scripts
# in connectors/ instead, since nothing calls *us* for those.
from connectors.chat_webhook import router as chat_router      # noqa: E402
from connectors.whatsapp_connector import router as whatsapp_router  # noqa: E402
app.include_router(chat_router)
app.include_router(whatsapp_router)


class Ticket(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    source: str                      # "email" | "chat" | "zendesk" | "whatsapp" | "manual"
    external_id: Optional[str] = None  # id from the source system, for dedup
    customer: str
    text: str
    category: str
    department: str
    sentiment: str
    sentiment_score: int
    priority: str
    sla_risk: int
    suggested_response: str
    status: str = "Open"              # Open | In Progress | Resolved | Reopened
    agent: Optional[str] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)
    resolved_at: Optional[datetime] = None
    first_response_min: Optional[int] = None
    csat: Optional[int] = None        # 1-5, set once a customer rates the resolution


class IngestRequest(BaseModel):
    source: str                      # which connector sent this
    external_id: Optional[str] = None
    customer: str
    text: str


class PreviewRequest(BaseModel):
    text: str


class TicketUpdate(BaseModel):
    status: Optional[str] = None       # Open | In Progress | Resolved | Reopened
    agent: Optional[str] = None
    suggested_response: Optional[str] = None
    csat: Optional[int] = None


@app.on_event("startup")
def on_startup():
    SQLModel.metadata.create_all(engine)


@app.post("/classify/preview")
def classify_preview(payload: PreviewRequest):
    """Runs the classifier without saving anything — used for the live
    'classification trace' preview while someone is typing a new ticket."""
    return run_classifier(payload.text)


@app.post("/tickets/ingest")
def ingest_ticket(payload: IngestRequest):
    """Every connector calls this. Text goes in, a classified ticket comes out."""
    with Session(engine) as session:
        # de-dupe: if this source+external_id was already ingested, skip
        if payload.external_id:
            existing = session.exec(
                select(Ticket).where(
                    Ticket.source == payload.source,
                    Ticket.external_id == payload.external_id,
                )
            ).first()
            if existing:
                return {"status": "duplicate", "ticket_id": existing.id}

        open_count = len(session.exec(
            select(Ticket).where(Ticket.status.in_(["Open", "In Progress"]))
        ).all())
        result = run_classifier(payload.text, queue_load=min(6, open_count // 8))

        ticket = Ticket(
            source=payload.source,
            external_id=payload.external_id,
            customer=payload.customer,
            text=payload.text,
            category=result["category"],
            department=result["department"],
            sentiment=result["sentiment"],
            sentiment_score=result["sentiment_score"],
            priority=result["priority"],
            sla_risk=result["sla_risk"],
            suggested_response=result["suggested_response"],
            agent=random.choice(AGENTS),
        )
        session.add(ticket)
        session.commit()
        session.refresh(ticket)
        return {"status": "created", "ticket": ticket, "scores": result["scores"]}


@app.get("/tickets")
def list_tickets(status: Optional[str] = None, category: Optional[str] = None, limit: int = 100):
    with Session(engine) as session:
        query = select(Ticket)
        if status:
            query = query.where(Ticket.status == status)
        if category:
            query = query.where(Ticket.category == category)
        query = query.order_by(Ticket.created_at.desc()).limit(limit)
        return session.exec(query).all()


@app.get("/tickets/{ticket_id}")
def get_ticket(ticket_id: int):
    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        if not ticket:
            raise HTTPException(404, "Ticket not found")
        return ticket


@app.patch("/tickets/{ticket_id}")
def update_ticket(ticket_id: int, payload: TicketUpdate):
    """Ticket management: change status, reassign agent, edit the reply
    before sending, or record CSAT once a customer rates the resolution."""
    with Session(engine) as session:
        ticket = session.get(Ticket, ticket_id)
        if not ticket:
            raise HTTPException(404, "Ticket not found")

        valid_statuses = {"Open", "In Progress", "Resolved", "Reopened"}
        if payload.status is not None:
            if payload.status not in valid_statuses:
                raise HTTPException(400, f"status must be one of {valid_statuses}")
            was_resolved = ticket.status == "Resolved"
            ticket.status = payload.status
            if payload.status == "Resolved" and not was_resolved:
                ticket.resolved_at = datetime.utcnow()
            elif payload.status != "Resolved":
                ticket.resolved_at = None

        if payload.agent is not None:
            ticket.agent = payload.agent
        if payload.suggested_response is not None:
            ticket.suggested_response = payload.suggested_response
        if payload.csat is not None:
            if not (1 <= payload.csat <= 5):
                raise HTTPException(400, "csat must be between 1 and 5")
            ticket.csat = payload.csat

        session.add(ticket)
        session.commit()
        session.refresh(ticket)
        return {"status": "updated", "ticket": ticket}


@app.get("/meta/agents")
def list_agents():
    return AGENTS


@app.get("/dashboard/stats")
def dashboard_stats():
    with Session(engine) as session:
        tickets = session.exec(select(Ticket)).all()
        if not tickets:
            return {"total": 0}
        total = len(tickets)
        open_count = sum(1 for t in tickets if t.status in ("Open", "In Progress"))
        critical = sum(1 for t in tickets if t.priority == "CRITICAL" and t.status != "Resolved")
        avg_sla = round(sum(t.sla_risk for t in tickets) / total)
        by_category = {}
        by_source = {}
        for t in tickets:
            by_category[t.category] = by_category.get(t.category, 0) + 1
            by_source[t.source] = by_source.get(t.source, 0) + 1
        return {
            "total": total, "open": open_count, "critical": critical,
            "avg_sla_risk": avg_sla, "by_category": by_category, "by_source": by_source,
        }
