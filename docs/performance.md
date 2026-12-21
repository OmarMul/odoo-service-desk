# Performance Benchmark (100,000 Tickets)

## Environment

- Odoo: `20.0` (Docker)
- PostgreSQL: `16`
- Dataset: **100,023** tickets (`100,000` seeded via `scripts/seed_tickets.py` + `23` demo records)

## Summary (Before vs After)

| Query / Screen | Before | After | Buffers (Before → After) | Plan Change | Speedup |
| --- | ---: | ---: | --- | --- | ---: |
| Overdue count (`state NOT IN ('done','cancelled') AND deadline < NOW()`) | 16.824 ms | 2.235 ms | `hit=1848` → `hit=39` | `Seq Scan` → `Index Only Scan` (`service_desk_ticket_open_deadline_idx`) | **7.5x** |
| Per-technician open workload (`GROUP BY technician_id`) | 17.637 ms | 5.789 ms | `hit=1848` → `hit=63` | `HashAggregate` → `Seq Scan` → `GroupAggregate` → `Index Only Scan` (`service_desk_ticket_open_technician_idx`) | **3.0x** |
| Ticket list page 1 (`ORDER BY priority DESC, id DESC LIMIT 80`) | 18.599 ms | 0.114 ms | `hit=1893` → `hit=4 read=1` | `Gather Merge` + `Sort` + `Parallel Seq Scan` → `Index Scan` (`service_desk_ticket_priority_id_idx`) | **163.1x** |
| Technicians list (`active_ticket_count` compute) | 526.49 ms (12 queries) | 12.16 ms (2 queries) | — | Naive `One2many` loop → 1 `search` + 1 `_read_group` (5 active technicians) | **43.3x** |
| Dashboard (`get_dashboard_data`) | 56.44 ms (5 queries) | 32.58 ms (5 queries) | — | Unindexed `Seq Scan` → indexed (4 ticket queries + 1 batched technician read) | **1.7x** |

> **Note on buffers:** The table is ~1,848 pages (~14.4 MB) and fully warm in RAM. The massive reduction in pages read (`1,848 → 39`, `1,848 → 63`, `1,893 → 5`) means these gains will be even larger on cold caches or larger tables.

## Changes Made

1. Added partial/composite indexes on `service_desk_ticket`:
   - `_open_deadline_idx`: `(deadline) WHERE state NOT IN ('done', 'cancelled')`
   - `_open_technician_idx`: `(technician_id) WHERE state NOT IN ('done', 'cancelled')`
   - `_priority_id_idx`: `(priority DESC, id DESC)`
   - `index=True` on `partner_id`, `device_id`, `category_id`.
2. Ran `VACUUM ANALYZE service_desk_ticket;` after upgrading so PostgreSQL's visibility map enabled `Index Only Scan`.
3. Replaced Python `len(record.ticket_ids...)` loops with batched `_read_group` calls in `technician.py`, `device.py`, and `res_partner.py`.
4. Built `get_dashboard_data()` using 4 grouped/count queries (`_read_group` + `search_count`) instead of fetching records into Python.

## ORM Profiling Notes (`odoo shell`, `service_desk_demo`)

Measured via `odoo shell -d service_desk_demo --no-http` on the same 100,023-ticket table (warm cache, median of 5 runs after 1 warmup; 3 runs for the slow `One2many` loop) with `env.invalidate_all()` before every run:

- **Technicians list (`active_ticket_count`):**
  - *Before (simulated naive `One2many` loop `len(tech.ticket_ids.filtered(...))` across 5 active technicians):* min `525.78 ms`, median `526.49 ms`, avg `551.52 ms`, **12 SQL queries** (scales O(N) with technicians).
  - *After (current batched `_read_group` in `technician.py`):* min `12.07 ms`, median `12.16 ms`, avg `12.15 ms`, **2 SQL queries** (1 `service_desk_technician` search + 1 grouped `service_desk_ticket` count; scales O(1) with technicians).
  - Both returned identical counts (`{1: 10001, 2: 10002, 3: 10002, 4: 10002, 5: 10000}`).
- **Dashboard (`get_dashboard_data`):**
  - *Before (PostgreSQL `enable_indexscan`, `enable_indexonlyscan`, and `enable_bitmapscan` set `off` locally in transaction):* min `56.11 ms`, median `56.44 ms`, avg `56.47 ms`, **5 SQL queries**.
  - *After (current indexes enabled):* min `32.18 ms`, median `32.58 ms`, avg `32.81 ms`, **5 SQL queries** (4 ticket queries — `state` group, overdue count, open-by-technician group, overdue-by-technician group — plus 1 batched `service_desk_technician` read for technician names on cold cache).
  - Output verified: `open=55015`, `overdue=23579`, `unassigned=5007`, `done=30006`.

## Tests

- `TestDashboard` (`test_dashboard_counts_as_manager`, `test_dashboard_respects_technician_record_rule`, `test_grouped_compute_counts`): **0 failed, 0 error(s) of 3 tests** (`0.23s`, `137 queries`).

## SQL Plans (`EXPLAIN (ANALYZE, BUFFERS)`)

### Before

```sql
-- 1. Overdue count
Aggregate  (cost=3907.20..3907.22 rows=1 width=8) (actual time=16.804..16.805 rows=1 loops=1)
  Buffers: shared hit=1848
  ->  Seq Scan on service_desk_ticket  (cost=0.00..3848.46 rows=23498 width=0) (actual time=0.005..15.836 rows=23578 loops=1)
        Filter: (((state)::text <> ALL ('{done,cancelled}'::text[])) AND (deadline < (now() AT TIME ZONE 'UTC'::text)))
        Rows Removed by Filter: 76445
        Buffers: shared hit=1848
Planning:
  Buffers: shared hit=201
Planning Time: 0.456 ms
Execution Time: 16.824 ms

-- 2. Per-technician open workload
HashAggregate  (cost=3372.58..3372.63 rows=5 width=12) (actual time=17.599..17.600 rows=7 loops=1)
  Group Key: technician_id
  Batches: 1  Memory Usage: 24kB
  Buffers: shared hit=1848
  ->  Seq Scan on service_desk_ticket  (cost=0.00..3098.29 rows=54859 width=4) (actual time=0.007..12.276 rows=55015 loops=1)
        Filter: ((state)::text <> ALL ('{done,cancelled}'::text[]))
        Rows Removed by Filter: 45008
        Buffers: shared hit=1848
Planning:
  Buffers: shared hit=208
Planning Time: 0.443 ms
Execution Time: 17.637 ms

-- 3. Ticket list page 1 (ORDER BY priority DESC, id DESC LIMIT 80)
Limit  (cost=5590.38..5599.58 rows=80 width=44) (actual time=16.634..18.548 rows=80 loops=1)
  Buffers: shared hit=1893
  ->  Gather Merge  (cost=5590.38..12356.64 rows=58837 width=44) (actual time=16.632..18.541 rows=80 loops=1)
        Workers Planned: 1
        Workers Launched: 1
        Buffers: shared hit=1893
        ->  Sort  (cost=4590.37..4737.46 rows=58837 width=44) (actual time=14.427..14.430 rows=52 loops=2)
              Sort Key: priority DESC, id DESC
              Sort Method: top-N heapsort  Memory: 36kB
              Buffers: shared hit=1893
              Worker 0:  Sort Method: top-N heapsort  Memory: 36kB
              ->  Parallel Seq Scan on service_desk_ticket  (cost=0.00..2436.37 rows=58837 width=44) (actual time=0.005..5.662 rows=50012 loops=2)
                    Buffers: shared hit=1848
Planning:
  Buffers: shared hit=163
Planning Time: 0.395 ms
Execution Time: 18.599 ms
```

### After

```sql
-- 1. Overdue count
Aggregate  (cost=576.94..576.95 rows=1 width=8) (actual time=2.213..2.214 rows=1 loops=1)
  Buffers: shared hit=39
  ->  Index Only Scan using service_desk_ticket_open_deadline_idx on service_desk_ticket  (cost=0.29..517.85 rows=23636 width=0) (actual time=0.041..1.275 rows=23578 loops=1)
        Index Cond: (deadline < (now() AT TIME ZONE 'UTC'::text))
        Heap Fetches: 60
        Buffers: shared hit=39
Planning:
  Buffers: shared hit=305
Planning Time: 0.728 ms
Execution Time: 2.235 ms

-- 2. Per-technician open workload
GroupAggregate  (cost=0.29..1311.47 rows=5 width=12) (actual time=1.065..5.763 rows=7 loops=1)
  Group Key: technician_id
  Buffers: shared hit=63
  ->  Index Only Scan using service_desk_ticket_open_technician_idx on service_desk_ticket  (cost=0.29..1036.53 rows=54979 width=4) (actual time=0.042..2.874 rows=55015 loops=1)
        Heap Fetches: 151
        Buffers: shared hit=63
Planning:
  Buffers: shared hit=316
Planning Time: 0.747 ms
Execution Time: 5.789 ms

-- 3. Ticket list page 1 (ORDER BY priority DESC, id DESC LIMIT 80)
Limit  (cost=0.29..8.12 rows=80 width=44) (actual time=0.077..0.096 rows=80 loops=1)
  Buffers: shared hit=4 read=1
  ->  Index Scan using service_desk_ticket_priority_id_idx on service_desk_ticket  (cost=0.29..9790.08 rows=100023 width=44) (actual time=0.077..0.091 rows=80 loops=1)
        Buffers: shared hit=4 read=1
Planning:
  Buffers: shared hit=252
Planning Time: 0.612 ms
Execution Time: 0.114 ms
```