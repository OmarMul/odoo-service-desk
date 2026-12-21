# Repair Service Desk (Odoo 20)

A full-stack **Odoo 20** module (`service_desk`) for managing hardware repair tickets end-to-end — from customer intake and Telegram bot creation to skill-based technician assignment, stage workflow enforcement, QWeb PDF repair reports, SQL analytics, an OWL live dashboard, and PostgreSQL indexing benchmarked at **100,000+ tickets**.

![Odoo](https://img.shields.io/badge/Odoo-20.0-714B67)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1)
![CI](https://github.com/OmarMul/odoo-service-desk/actions/workflows/ci.yml/badge.svg)
![License](https://img.shields.io/badge/License-MIT-green)

---

## Problem

Small and mid-sized repair shops often track broken devices across spreadsheets, chat threads, and paper slips. That leads to lost repair history, missed SLA deadlines, technicians being overloaded or assigned devices outside their skill set, duplicate tickets from chat bots, and slow reporting screens as ticket volume grows.

**Repair Service Desk** solves this inside a single Odoo 20 addon with strict role-based security, deterministic workflow rules, asynchronous external notifications, and verified query performance.

---

## Key Features

- **Core data model:** Customers (`res.partner`) → Devices (`service.desk.device`, unique serial numbers, warranty checks) → Tickets (`service.desk.ticket`, auto-generated `TKT/YYYY/00001` sequence).
- **Hierarchical device categories:** Parent/child tree using `_parent_store` (`parent_path`), recursive full-path computation (`complete_name`), and cycle prevention (`_has_cycle()`).
- **Enforced ticket workflow:** `New → Assigned → In Repair → Waiting → Done / Cancelled`. Invalid jumps, moving to `Assigned` without a technician, and reopening closed/cancelled tickets raise clear errors.
- **Priority SLAs & overdue tracking:** Automatic deadlines by priority (`Urgent`: 4h, `High`: 24h, `Normal`: 72h, `Low`: 168h) with live overdue flags.
- **Skill- and workload-based assignment:** Standalone `TechnicianAssigner` service (`services/assignment.py`) matches skills across the category ancestor chain, enforces per-technician `max_concurrent_tickets`, breaks ties deterministically by ID, and uses a single grouped query.
- **Role-based security (Odoo 20 `ir.access`):** Unified ACL + record-rule definitions for **Customer Service**, **Technician** (sees/updates only assigned tickets and own analytics rows), and **Manager** (full CRUD including configuration).
- **PDF repair reports:** Printable QWeb PDF report (`Repair Report`) attached to ticket records with customer, device, warranty, fault notes, and dates.
- **Telegram webhook integration:**
  - Public JSON endpoint `POST /service_desk/telegram/webhook`.
  - Constant-time header verification (`hmac.compare_digest` on `X-Telegram-Bot-Api-Secret-Token`).
  - Database-enforced idempotency (`UNIQUE(telegram_update_id)` + savepoint retry handling for concurrent duplicates).
  - Asynchronous outbound status updates via `ir.cron` (every 1 minute) with bounded retries (`MAX_NOTIFY_RETRIES = 3`) and a 5-second HTTP timeout.
- **SQL analytics report:** Read-only PostgreSQL view (`service.desk.ticket.report`) powering Pivot, Graph, and List views for ticket count, average repair time (hours), and overdue rate (%).
- **OWL live dashboard:** Real-time KPI cards (Open, Overdue, Unassigned, Done) and per-technician breakdown fetched in **4 grouped/count queries** (`get_dashboard_data()`). Clicking any card or technician row opens the filtered ticket list.
- **100,000-ticket benchmark:** Seed script (`scripts/seed_tickets.py`) and documented `EXPLAIN (ANALYZE, BUFFERS)` before/after plans in [docs/performance.md](docs/performance.md).

---

## Performance Highlights (100,023 Tickets)

Benchmarked on Odoo 20.0 + PostgreSQL 16 (full SQL plans and methodology in [docs/performance.md](docs/performance.md)):

| Query / Screen                    |    Before |    After | Buffers (Before → After)        |           Speedup |
| --------------------------------- | --------: | -------: | -------------------------------- | ----------------: |
| Overdue count                     | 16.824 ms | 2.235 ms | `hit=1848` → `hit=39`       |   **7.5×** |
| Per-technician open workload      | 17.637 ms | 5.789 ms | `hit=1848` → `hit=63`       |   **3.0×** |
| Ticket list page 1 (`LIMIT 80`) | 18.599 ms | 0.114 ms | `hit=1893` → `hit=4 read=1` | **163.1×** |

---

## Architecture & Design

See [docs/design.md](docs/design.md) for:

- Complete database schema (ERD + model table)
- Ticket workflow state diagram
- Three key architectural decisions and their trade-offs
- Odoo 20-specific implementation notes (`ir.access.csv`, `models.Constraint`, `models.Index`, OWL plugins)

---

## Screenshots

Screenshots belong in [docs/screenshots/](docs/screenshots/). See [docs/screenshots/README.md](docs/screenshots/README.md) for the capture checklist.

### Service Desk Dashboard (100,000+ tickets)

![Service Desk Dashboard](docs/screenshots/dashboard.png)

<!-- Once captured, uncomment and verify filenames:
![Service Desk Dashboard](docs/screenshots/dashboard.png)
### Ticket Kanban Board
![Ticket Kanban Board](docs/screenshots/ticket_kanban.png)

### Ticket Form View
![Ticket Form View](docs/screenshots/ticket_form.png)

### SQL Ticket Analytics (Pivot View)
![Ticket Analytics Pivot](docs/screenshots/analytics_pivot.png)

### Repair Report (QWeb PDF Preview)
![PDF Repair Report](docs/screenshots/repair_report_pdf.png)
-->

---

## Quick Start (Docker Compose)

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) (or Docker Engine + Compose v2)
- Git

### 1. Clone and configure environment

```bash
git clone https://github.com/OmarMul/odoo-service-desk.git
cd odoo-service-desk
cp .env.example .env
```

> **Note:** On PowerShell, use `Copy-Item .env.example .env`.
> The default `.env.example` values let Odoo start locally immediately; Telegram credentials are optional unless you test the bot webhook.

### 2. Start PostgreSQL and Odoo 20

```bash
docker compose up -d
```

Check that both containers are running and healthy:

```bash
docker compose ps
docker compose logs -f web
```

### 3. Initialize a database and install `service_desk`

**Option A — CLI (fastest, includes demo data):**

```bash
docker compose exec web odoo -d service_desk -i service_desk --stop-after-init
docker compose restart web
```

Add `--without-demo` if you want a blank database without sample records.

**Option B — Web UI:**

1. Open [http://localhost:8069](http://localhost:8069).
2. Create a database (with **Demo data** checked if you want sample users and tickets).
   The master password configured in `config/odoo.conf` can be replaced with your own for non-local environments.
3. Go to **Apps**, clear the default *Apps* filter if needed, search for **Service Desk**, and click **Activate**.

Open [http://localhost:8069](http://localhost:8069) and click **Service Desk** in the app switcher.

### Demo Accounts

When installed with demo data, the module creates ready-to-use users for each role (password equals login):

| Role                    | Login           | Password        | Access                                              |
| ----------------------- | --------------- | --------------- | --------------------------------------------------- |
| Manager                 | `mgr_mona`    | `mgr_mona`    | Full CRUD + Configuration (categories, technicians) |
| Customer Service        | `cs_cara`     | `cs_cara`     | Create/edit customers' devices and tickets          |
| Technician              | `tech_alex`   | `tech_alex`   | Read/update only assigned tickets & own analytics   |
| Technician              | `tech_samira` | `tech_samira` | Read/update only assigned tickets & own analytics   |
| Technician (generalist) | `tech_maya`   | `tech_maya`   | Skilled at root `Electronics` category            |
| Technician (capacity=2) | `tech_larry`  | `tech_larry`  | Already at full capacity in demo data               |
| Technician (no skills)  | `tech_noor`   | `tech_noor`   | Edge case for assignment tests                      |

---

## Optional: Telegram Bot Integration

1. Create a bot with `@BotFather` and set both variables in `.env`:

   ```env
   TELEGRAM_BOT_TOKEN=<your-bot-token>
   TELEGRAM_WEBHOOK_SECRET=<random-secret-string>
   ```
2. Restart the web container so it picks up the new environment variables:

   ```bash
   docker compose up -d --force-recreate web
   ```

   *(Alternatively, set `service_desk.telegram_bot_token` and `service_desk.telegram_webhook_secret` in Odoo under **Settings → Technical → Parameters → System Parameters**.)*
3. Expose port `8069` over HTTPS with a tunnel (e.g., Cloudflare Tunnel or ngrok), then register the webhook with Telegram:

   ```bash
   curl -X POST "https://api.telegram.org/bot<TOKEN>/setWebhook" \
     -d "url=https://<YOUR-TUNNEL-HOST>/service_desk/telegram/webhook" \
     -d "secret_token=<YOUR-WEBHOOK-SECRET>"
   ```

Never commit `.env` or bot tokens to Git.

---

## Running Tests

The module includes **20 automated tests** across 5 files covering workflow rules, PDF rendering, skill/workload assignment, role security, Telegram webhook security/idempotency/retries, SQL report accuracy, and dashboard aggregation:

- `tests/test_ticket.py` — sequence, SLA deadlines, overdue flags, valid/invalid transitions, QWeb HTML/PDF rendering
- `tests/test_assignment.py` — skill inheritance, lowest-load routing, tie-breaking, capacity/unskilled errors
- `tests/test_security.py` — `ir.access` rules for Manager, Customer Service, and Technician (including SQL report)
- `tests/test_webhook.py` — secret verification, idempotent replay, concurrent `IntegrityError` handling, cron retry flow, SQL report calculation
- `tests/test_dashboard.py` — live KPI counts, technician record rule isolation, grouped computed fields

Run the exact same command as GitHub Actions CI (`.github/workflows/ci.yml`):

```bash
docker compose run --rm web odoo \
  -d ci_test \
  -i service_desk \
  --db-filter=^ci_test$ \
  --test-tags /service_desk \
  --without-demo \
  --stop-after-init
```

CI runs automatically on every push and pull request to `main`.

---

## Seeding 100,000 Tickets for Benchmarking

```bash
docker exec -i odoo_service_desk_web odoo shell -d service_desk --no-http < scripts/seed_tickets.py
```

Remove the seeded rows afterwards:

```bash
docker exec -i odoo_service_desk_db psql -U odoo -d service_desk \
  -c "DELETE FROM service_desk_ticket WHERE reference LIKE 'SEED-%'; ANALYZE service_desk_ticket;"
```

See [docs/performance.md](docs/performance.md) for the recorded `EXPLAIN (ANALYZE, BUFFERS)` results.

---

## Troubleshooting

| Symptom                            | Fix                                                                                                                                           |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------- |
| Port `8069` already in use       | Change `ODOO_PORT` in `.env` (e.g., `ODOO_PORT=8070`) and restart                                                                       |
| Database connection refused        | Wait for `db` healthcheck (`docker compose ps`) and inspect `docker compose logs db`                                                    |
| Module doesn't appear in Apps      | Ensure you started inside repo root so `./addons` mounts to `/mnt/extra-addons`, then **Apps → Update Apps List** (developer mode) |
| Telegram returns `403 Forbidden` | Confirm `TELEGRAM_WEBHOOK_SECRET` in `.env` matches the `secret_token` sent in `setWebhook`                                           |
| Clean restart from scratch         | `docker compose down -v` removes containers and database volumes                                                                            |

---

## Project Structure

```text
odoo-service-desk/
├── README.md
├── LICENSE
├── .gitignore
├── .env.example
├── docker-compose.yml
├── config/odoo.conf
├── .github/workflows/ci.yml
├── docs/
│   ├── design.md
│   ├── performance.md
│   └── screenshots/
├── scripts/
│   └── seed_tickets.py
└── addons/service_desk/
    ├── __init__.py
    ├── __manifest__.py
    ├── controllers/telegram.py
    ├── data/{cron.xml,sequence.xml}
    ├── demo/demo.xml
    ├── models/{device.py,device_category.py,res_partner.py,technician.py,ticket.py}
    ├── report/{repair_report_templates.xml,ticket_report.py,ticket_report_views.xml}
    ├── security/{groups.xml,ir.access.csv}
    ├── services/{assignment.py,telegram_client.py}
    ├── static/src/dashboard/{dashboard.js,dashboard.scss,dashboard.xml}
    ├── tests/{common.py,test_assignment.py,test_dashboard.py,test_security.py,test_ticket.py,test_webhook.py}
    └── views/{device_category_views.xml,device_views.xml,menus.xml,res_partner_views.xml,technician_views.xml,ticket_views.xml}
```

---

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 Omar Yasser.
