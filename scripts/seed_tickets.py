"""Seed 100,000 realistic service desk tickets for benchmarking.

Run inside Odoo shell:
    docker exec -i odoo_service_desk_web odoo shell -d <DB_NAME> --no-http < scripts/seed_tickets.py

To remove seeded tickets afterwards:
    docker exec -i odoo_service_desk_db psql -U odoo -d <DB_NAME> \
        -c "DELETE FROM service_desk_ticket WHERE reference LIKE 'SEED-%'; ANALYZE service_desk_ticket;"
"""

import os

SEED_COUNT = int(os.environ.get("SEED_COUNT", "100000"))
BATCH_SIZE = 25000


def ensure_base_data(env):
    Category = env["service.desk.device.category"]
    categories = Category.search([], limit=10)
    if not categories:
        root = Category.create({"name": "Bench Electronics"})
        categories = Category.create([
            {"name": "Bench Laptops", "parent_id": root.id},
            {"name": "Bench Phones", "parent_id": root.id},
            {"name": "Bench Printers", "parent_id": root.id},
        ])

    Partner = env["res.partner"]
    partners = Partner.search([("email", "like", "bench_%@example.com")], limit=50)
    if not partners:
        partners = Partner.create([
            {"name": f"Bench Customer {i}", "email": f"bench_{i}@example.com"}
            for i in range(1, 51)
        ])

    Device = env["service.desk.device"]
    devices = Device.search([("serial_number", "like", "BENCH-SN-%")], limit=200)
    if not devices:
        devices = Device.create([
            {
                "name": f"Bench Device {i}",
                "serial_number": f"BENCH-SN-{i:04d}",
                "category_id": categories[i % len(categories)].id,
                "partner_id": partners[i % len(partners)].id,
            }
            for i in range(1, 201)
        ])

    Technician = env["service.desk.technician"]
    technicians = Technician.search([("active", "=", True)], limit=20)
    if not technicians:
        tech_group = env.ref("service_desk.group_service_desk_technician")
        users = env["res.users"].create([
            {
                "name": f"Bench Tech {i}",
                "login": f"bench_tech_{i}",
                "group_ids": [(6, 0, [tech_group.id])],
            }
            for i in range(1, 11)
        ])
        technicians = Technician.create([
            {
                "name": f"Bench Tech {i}",
                "user_id": user.id,
                "skill_category_ids": [(6, 0, categories.ids)],
                "max_concurrent_tickets": 5000,
            }
            for i, user in enumerate(users, start=1)
        ])

    env.cr.commit()
    return devices, technicians


def seed_tickets(env, count=SEED_COUNT):
    devices, technicians = ensure_base_data(env)
    device_rows = [(d.id, d.partner_id.id, d.category_id.id) for d in devices]
    tech_ids = technicians.ids
    uid = env.uid

    env.cr.execute(
        "SELECT COUNT(*) FROM service_desk_ticket WHERE reference LIKE 'SEED-%'"
    )
    existing = env.cr.fetchone()[0]
    if existing >= count:
        print(f"Already have {existing} seeded tickets. Nothing to do.")
        return

    remaining = count - existing
    start_num = existing + 1
    end_num = existing + remaining
    print(f"Inserting {remaining} tickets (SEED-{start_num:06d} .. SEED-{end_num:06d})...")

    for batch_start in range(start_num, end_num + 1, BATCH_SIZE):
        batch_end = min(batch_start + BATCH_SIZE - 1, end_num)
        env.cr.execute(
            """
            WITH devs AS (
                SELECT
                    row_number() OVER () - 1 AS idx,
                    d.id AS device_id,
                    d.partner_id AS partner_id,
                    d.category_id AS category_id
                FROM service_desk_device d
                WHERE d.id = ANY(%s)
            ),
            techs AS (
                SELECT
                    row_number() OVER () - 1 AS idx,
                    t_id AS technician_id
                FROM unnest(%s::int[]) AS t_id
            ),
            params AS (
                SELECT
                    (SELECT COUNT(*) FROM devs) AS dev_cnt,
                    (SELECT COUNT(*) FROM techs) AS tech_cnt
            ),
            gen AS (
                SELECT
                    gs,
                    CASE
                        WHEN gs %% 20 = 0 THEN 'new'
                        WHEN gs %% 10 IN (1, 2) THEN 'assigned'
                        WHEN gs %% 10 IN (3, 4) THEN 'in_repair'
                        WHEN gs %% 10 = 5 THEN 'waiting'
                        WHEN gs %% 10 IN (6, 7, 8) THEN 'done'
                        ELSE 'cancelled'
                    END AS state,
                    (gs %% 4)::text AS priority,
                    (NOW() AT TIME ZONE 'UTC') - ((gs %% 90) || ' days')::interval
                        - ((gs %% 24) || ' hours')::interval AS created_at,
                    ((gs %% 14) - 5) || ' days' AS deadline_offset
                FROM generate_series(%s, %s) AS gs
            )
            INSERT INTO service_desk_ticket (
                reference,
                name,
                partner_id,
                device_id,
                category_id,
                technician_id,
                priority,
                state,
                deadline,
                closed_date,
                notify_pending,
                notify_retries,
                create_uid,
                write_uid,
                create_date,
                write_date
            )
            SELECT
                'SEED-' || lpad(g.gs::text, 6, '0'),
                'Seeded repair issue #' || g.gs,
                d.partner_id,
                d.device_id,
                d.category_id,
                CASE
                    WHEN g.state = 'new' THEN NULL
                    ELSE t.technician_id
                END,
                g.priority,
                g.state,
                (NOW() AT TIME ZONE 'UTC') + g.deadline_offset::interval,
                CASE
                    WHEN g.state = 'done'
                    THEN LEAST(g.created_at + (((g.gs %% 96) + 1) || ' hours')::interval, NOW() AT TIME ZONE 'UTC')
                    ELSE NULL
                END,
                FALSE,
                0,
                %s,
                %s,
                g.created_at,
                g.created_at
            FROM gen g
            CROSS JOIN params p
            JOIN devs d ON d.idx = (g.gs %% p.dev_cnt)
            JOIN techs t ON t.idx = (g.gs %% p.tech_cnt)
            """,
            (
                [r[0] for r in device_rows],
                tech_ids,
                batch_start,
                batch_end,
                uid,
                uid,
            ),
        )
        env.cr.commit()
        print(f"  inserted through {batch_end}")

    env.cr.execute("ANALYZE service_desk_ticket")
    env.cr.commit()
    print(f"Done. Total seeded tickets: {count}")


seed_tickets(env)