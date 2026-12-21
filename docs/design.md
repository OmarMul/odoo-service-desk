# Design Notes: Repair Service Desk

This document covers the database schema, ticket state machine, three core engineering decisions with their trade-offs, and Odoo 20 conventions used in `service_desk`.

---

## 1. Database Schema

### Entity-Relationship Diagram

```mermaid
erDiagram
    RES_PARTNER ||--o{ SERVICE_DESK_DEVICE : owns
    RES_PARTNER ||--o{ SERVICE_DESK_TICKET : submits
    SERVICE_DESK_DEVICE_CATEGORY ||--o{ SERVICE_DESK_DEVICE_CATEGORY : parent_of
    SERVICE_DESK_DEVICE_CATEGORY ||--o{ SERVICE_DESK_DEVICE : classifies
    SERVICE_DESK_DEVICE_CATEGORY ||--o{ SERVICE_DESK_TICKET : "stored related"
    SERVICE_DESK_DEVICE ||--o{ SERVICE_DESK_TICKET : "reported for"
    RES_USERS ||--o| SERVICE_DESK_TECHNICIAN : links
    SERVICE_DESK_TECHNICIAN }o--o{ SERVICE_DESK_DEVICE_CATEGORY : skilled_in
    SERVICE_DESK_TECHNICIAN ||--o{ SERVICE_DESK_TICKET : assigned_to
    SERVICE_DESK_TICKET ||--|| SERVICE_DESK_TICKET_REPORT : "SQL view"

    RES_PARTNER {
        int id PK
        string name
        string ref "tg:<chat_id> for Telegram users"
    }

    SERVICE_DESK_DEVICE_CATEGORY {
        int id PK
        string name
        int parent_id FK
        string parent_path "indexed materialised path"
        string complete_name "stored recursive path"
    }

    SERVICE_DESK_DEVICE {
        int id PK
        string name
        string serial_number UK
        int category_id FK
        int partner_id FK
        date purchase_date
        date warranty_expiry
    }

    SERVICE_DESK_TECHNICIAN {
        int id PK
        string name
        int user_id FK, UK
        int max_concurrent_tickets "CHECK > 0"
        bool active
    }

    SERVICE_DESK_TICKET {
        int id PK
        string reference "TKT/YYYY/00001"
        string name
        int partner_id FK
        int device_id FK
        int category_id FK "stored related, indexed"
        int technician_id FK "nullable, indexed"
        string priority "0..3"
        string state "indexed"
        datetime deadline
        datetime closed_date
        string telegram_update_id UK "nullable"
        string telegram_chat_id "indexed"
        bool notify_pending
        int notify_retries
        string notify_last_error
    }

    SERVICE_DESK_TICKET_REPORT {
        int id PK "SQL view (_auto=False)"
        int ticket_id FK
        int partner_id FK
        int technician_id FK
        int category_id FK
        string state
        string priority
        int ticket_count "1 per row"
        float repair_hours "closed - created"
        float overdue_rate "0.0 or 100.0"
    }
```

### Model & Constraint Summary

| Model / View | Table | Key Constraints & Indexes |
| --- | --- | --- |
| `service.desk.device.category` | `service_desk_device_category` | `_parent_store = True`, indexed `parent_id` & `parent_path`, `_has_cycle()` recursion check |
| `service.desk.device` | `service_desk_device` | `UNIQUE(serial_number)`, warranty date check (`warranty_expiry >= purchase_date`), `ondelete="restrict"` on category, `cascade` on partner |
| `service.desk.technician` | `service_desk_technician` | `UNIQUE(user_id)`, `CHECK(max_concurrent_tickets > 0)`, M2M skill categories |
| `service.desk.ticket` | `service_desk_ticket` | `UNIQUE(telegram_update_id)`, partial index `_open_deadline_idx`, partial index `_open_technician_idx`, composite `_priority_id_idx`, indexed `partner_id`, `device_id`, `category_id`, `technician_id`, `state`, `telegram_chat_id` |
| `service.desk.ticket.report` | `service_desk_ticket_report` | Read-only PostgreSQL view (`_auto = False`) computing `repair_hours` and `overdue_rate` inside SQL |
| `res.partner` (inherited) | `res_partner` | Added `device_ids`, `ticket_ids`, and batched `_read_group` counts (`device_count`, `ticket_count`) |

### Ticket Workflow State Machine

Enforced in `ServiceTicket.write()` via `ALLOWED_TRANSITIONS`:

```mermaid
stateDiagram-v2
    [*] --> new
    new --> assigned : technician assigned
    new --> cancelled
    assigned --> in_repair
    assigned --> waiting
    assigned --> cancelled
    in_repair --> waiting
    in_repair --> done : sets closed_date
    in_repair --> cancelled
    waiting --> in_repair
    waiting --> done : sets closed_date
    waiting --> cancelled
    done --> [*]
    cancelled --> [*]
```

---

## 2. Three Key Design Decisions & Trade-offs

### Decision 1: Partial & Composite Indexes + Grouped Queries (Instead of Stored Counters or External Caching)

- **Context:** At 100,023 tickets, the dashboard KPIs (overdue count, per-technician open workload) and default ticket list (`ORDER BY priority DESC, id DESC LIMIT 80`) caused full sequential scans over 1,848–1,893 heap pages, while `One2many` computed counts caused N+1 queries inside loops.
- **Choice:**
  1. Added partial indexes filtered to open tickets (`WHERE state NOT IN ('done', 'cancelled')`) on `(deadline)` and `(technician_id)`, plus a composite index on `(priority DESC, id DESC)`.
  2. Replaced Python record-set loops (`len(record.ticket_ids)`) with batched `_read_group` calls in `technician.py`, `device.py`, and `res_partner.py`.
  3. Kept `get_dashboard_data()` strictly to **4 grouped/count queries** directly against PostgreSQL.
- **Alternatives considered:**
  - *Denormalized counter columns* (`open_ticket_count` stored on technician): faster reads, but risky drift on bulk SQL writes, stage changes, or deletions.
  - *Redis / in-memory cache*: adds infrastructure complexity and cache-invalidation bugs, especially with per-technician record rules where every user sees a different subset of tickets.
- **Trade-offs:**
  - **Pros:** Always consistent with live data and record rules; zero extra infrastructure; dramatic I/O drop (e.g., `1,848 → 39` pages on overdue count, `1,893 → 5` pages on page 1 list load, **3.0×–163.1×** faster execution).
  - **Cons:** Small extra write overhead on index maintenance; `Index Only Scan` efficiency depends on PostgreSQL's visibility map staying updated via `VACUUM ANALYZE`.

### Decision 2: Database-Enforced Webhook Idempotency + Async Retry Queue (Instead of Inline Sending or App-Level Locks)

- **Context:** Telegram retries webhook deliveries on slow or failed responses and can send duplicate `update_id` payloads concurrently. Outbound Telegram API calls are external HTTP requests that can stall or fail.
- **Choice:**
  1. Verify every request with `hmac.compare_digest` against `X-Telegram-Bot-Api-Secret-Token` (constant-time comparison prevents timing leaks).
  2. Enforce `UNIQUE(telegram_update_id)` in PostgreSQL and wrap `Ticket.create()` inside `cr.savepoint()`. If two requests race past the pre-check `search()`, catching `IntegrityError` cleanly returns `200 OK` with `duplicate: true` instead of a 500 error or duplicate ticket.
  3. Never call Telegram inside the webhook or `ticket.write()`. Stage changes on Telegram-linked tickets only flag `notify_pending = True`, and a scheduled `ir.cron` job sends messages every minute with a 5-second timeout and up to `MAX_NOTIFY_RETRIES = 3` attempts, recording `notify_last_error`.
- **Alternatives considered:**
  - *Check-then-insert without DB constraint*: fails under concurrent retries (TOCTOU race condition).
  - *Synchronous `requests.post` inside `write()`*: blocks user UI clicks when Telegram is slow and risks rolling back ticket updates on network errors.
- **Trade-offs:**
  - **Pros:** Exactly-once ticket creation even across multiple Odoo workers; fast, predictable webhook responses; resilient to transient Telegram outages.
  - **Cons:** Eventual consistency (up to ~1 minute delay before the customer receives a status update) and three extra notification tracking columns on `service_desk_ticket`.

### Decision 3: Standalone `TechnicianAssigner` Service with `parent_path` Skill Inheritance (Instead of Embedding Logic in the Model)

- **Context:** Assigning a ticket requires traversing device category hierarchies (e.g., a technician skilled in `Electronics` should handle `Electronics / Smartphones / Android / Samsung`), checking active status and `max_concurrent_tickets`, picking the lowest open workload, and handling ties and failure cases cleanly.
- **Choice:**
  1. Extract the rule into a dedicated plain-Python class `TechnicianAssigner` in `services/assignment.py`, keeping `ServiceTicket.action_assign_technician()` as a thin orchestrator.
  2. Leverage Odoo's `_parent_store = True` (`parent_path`, e.g. `"1/4/9/"`) to collect all ancestor category IDs in O(depth) string parsing without recursive SQL queries.
  3. Fetch open workloads for all candidate technicians in a single `_read_group`, filter by capacity, and select `min(eligible, key=lambda t: (workload.get(t.id, 0), t.id))` for deterministic tie-breaking.
- **Alternatives considered:**
  - *Inline logic inside `ticket.py`*: harder to read and encourages bloating the ORM model as business rules grow.
  - *Exact leaf-category matching*: forces managers to manually assign every subcategory to every generalist technician.
- **Trade-offs:**
  - **Pros:** Clean separation of concerns; deterministic, easily testable OOP logic; hierarchy-aware matching without extra DB round-trips.
  - **Cons:** One extra service layer to maintain; relies on Odoo keeping `parent_path` consistent on category reparenting (which `_parent_store` handles automatically through the ORM).

---

## 3. Odoo 20 Specific Notes

This project intentionally targets **Odoo 20.0**, which differs from older tutorials (Odoo 16–18) in a few notable ways:

- **Unified security model (`security/ir.access.csv`):** Access rights (CRUD) and record-rule domains live together in `ir.access` instead of separate `ir.model.access.csv` and `ir.rule` XML files.
- **Group privileges (`res.groups.privilege`):** Groups in `security/groups.xml` reference `privilege_id` instead of legacy `category_id`.
- **SQL constraints & indexes on models:** Declared via `models.Constraint(...)` and `models.Index(...)` class attributes instead of `_sql_constraints`.
- **OWL dashboard plugins:** `dashboard.js` uses `proxy` and `usePlugin(ORM)` / `usePlugin(ActionPlugin)` from Odoo 20's web framework (`@odoo/owl`, `@web/core/orm_plugin`).
- **SQL analytics view (`_auto = False`):** `TicketReport` uses `aggregator="sum"` / `aggregator="avg"` (replacing legacy `group_operator`).
- **Config parameter API:** Uses typed `get_str()` / `set_str()` instead of `get_param()` / `set_param()`.
