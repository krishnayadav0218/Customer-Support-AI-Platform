# Support Ops Ingest Backend

Yeh backend Email, Chat, Zendesk, aur WhatsApp — sabhi sources se aane wala
customer message ek hi jagah collect karta hai, AI se classify karta hai
(category / sentiment / priority / SLA risk), aur database mein store karta
hai. Dashboard yahi se data fetch karta hai.

## 1. Install & run

```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```

Local testing ke liye SQLite use hota hai (`tickets.db` file). Production ke
liye Postgres pe switch karne ke liye:

```bash
export DATABASE_URL="postgresql://user:pass@host:5432/supportdb"
```

## 2. Sources add karna

Har source ek alag tareeke se kaam karta hai:

| Source   | Type    | File                              | Kaise chalega |
|----------|---------|------------------------------------|----------------|
| Email    | Polling | connectors/email_connector.py      | Cron/scheduler har 1-2 min |
| Chat     | Webhook | connectors/chat_webhook.py         | main.py mein already mounted, widget seedha isko call karega |
| Zendesk  | Polling | connectors/zendesk_connector.py    | Cron/scheduler har 1-5 min |
| WhatsApp | Webhook | connectors/whatsapp_connector.py   | main.py mein already mounted, Meta seedha isko call karega |

**Polling wale (Email, Zendesk)**: inhe khud koi call nahi karta, yeh khud
API ko poochte hain "koi naya message hai kya". Isliye inhe cron job ya
scheduler se baar-baar chalana padta hai:

```bash
# crontab -e
*/2 * * * * cd /path/to/support_backend && python3 connectors/email_connector.py
*/5 * * * * cd /path/to/support_backend && python3 connectors/zendesk_connector.py
```

**Webhook wale (Chat, WhatsApp)**: yeh already `main.py` mein mount ho chuke
hain (`/chat/webhook`, `/whatsapp/webhook`). Bas apna chat widget ya
WhatsApp Business API console mein apne server ka URL daal do — jab bhi
customer message bhejega, woh seedha yahan aa jayega. Koi cron nahi chahiye.

Environment variables (`.env` file ya export karke set karein):

```
EMAIL_HOST=imap.gmail.com
EMAIL_USER=support@yourcompany.com
EMAIL_PASS=your_app_password

ZENDESK_SUBDOMAIN=yourcompany
ZENDESK_EMAIL=you@yourcompany.com
ZENDESK_API_TOKEN=your_token

WHATSAPP_VERIFY_TOKEN=some_secret_you_choose

INGEST_URL=http://localhost:8000/tickets/ingest
```

## 3. Endpoints

- `POST /tickets/ingest` — unified entry point, har connector isko call karta hai
- `GET /tickets` — filter by status/category
- `GET /tickets/{id}` — ek ticket ki detail
- `GET /dashboard/stats` — dashboard ke liye aggregate numbers (by category, by source, avg SLA risk, etc.)
- `POST /chat/webhook`, `GET+POST /whatsapp/webhook` — push-based connectors, already mounted

## 4. Classification engine

`classifier.py` mein hai — abhi keyword-weighted scoring (TF-IDF jaisa
approach) use ho raha hai. Isko upgrade karne ka path:

1. Keyword scoring (abhi) 
2. scikit-learn `TfidfVectorizer` + `LogisticRegression` — labeled data pe train karke
3. sentence-transformers embeddings
4. LLM API call (Claude) — sabse accurate, per-ticket cost thoda zyada
