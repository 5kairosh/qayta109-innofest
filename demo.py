"""Synthetic competition data. The demo contains no real resident records."""

from contextlib import closing
from datetime import datetime, timedelta, timezone
from secrets import token_bytes

import storage

DEMO_PASSWORD = "Qayta109!Demo"
ROLES = ("resident", "operator", "dispatcher", "technician")
DEMO_IDS = {role: f"acct-{role}-demo" for role in ROLES}
DEMO_ORG = "org-demo-utilities"
STREET = "Демо көшесі, 12"
ROAD_REPORT = "Жолда шұңқыр пайда болды."
SETTLEMENT = "Қызылорда"


def initialize(db_path=storage.DEFAULT_DB_PATH):
    storage.init_db(db_path)
    with closing(storage._connect(db_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS demo_seed (version INTEGER PRIMARY KEY)")
        if db.execute("SELECT 1 FROM demo_seed WHERE version=1").fetchone():
            return
        accounts = []
        for role in ROLES:
            salt, digest = storage._password_hash(DEMO_PASSWORD, token_bytes(16))
            org = DEMO_ORG if role in ("dispatcher", "technician") else None
            accounts.append((DEMO_IDS[role], f"demo-{role}", role, salt, digest, storage._now(), org))
        db.executemany(
            """INSERT OR IGNORE INTO accounts
               (account_id,username,role,password_salt,password_hash,created_at,organization_id)
               VALUES(?,?,?,?,?,?,?)""", accounts
        )
        db.execute("UPDATE organizations SET name=? WHERE organization_id=?",
                   ("Қалалық инфрақұрылым қызметі · демо", DEMO_ORG))
        rows = [
            ("109024", "demo-road", "road", "resolved", ROAD_REPORT, SETTLEMENT, STREET),
            ("109031", "demo-road", "road", "new", ROAD_REPORT, SETTLEMENT, STREET),
            ("109035", "demo-light", "lighting", "new", "Көше шамы жанбай тұр.",
             SETTLEMENT, "Демо көшесі, 24"),
            ("109036", "demo-water", "water", "sent_to_org", "Су қысымы төмендеп кетті.",
             SETTLEMENT, "Сынақ көшесі, 4"),
            ("109037", "demo-waste", "waste", "assigned", "Қоқыс контейнері толып тұр.",
             "Арал", "Демо көшесі, 8"),
            ("109038", "demo-heat", "heating", "repair_reported", "Үйде жылу жоқ батарея суық.",
             "Шиелі", "Сынақ көшесі, 5"),
            ("109039", "demo-power", "electricity", "returned_to_109", "Үйде электр жарығы өшіп қалды.",
             "Жаңақорған", "Сынақ көшесі, 9"),
        ]
        now = datetime.now(timezone.utc)
        for index, (rid, iid, category, status, text, settlement, address) in enumerate(rows):
            start = now - timedelta(days=len(rows) - index)
            created = start.isoformat(timespec="seconds")
            review = int(rid == "109031")
            db.execute(
                """INSERT OR IGNORE INTO issue_passports
                   (issue_id,settlement,category,current_status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                (iid, settlement, category, status, created, created),
            )
            if review:
                db.execute("UPDATE issue_passports SET review_required=1,updated_at=? WHERE issue_id=?",
                           (created, iid))
            rank = storage.STATUSES.index(status)
            db.execute(
                """INSERT OR IGNORE INTO requests
                   (request_id,resident_id,organization_id,specialist_id,issue_id,status,ai_category,
                    review_required,created_at,updated_at,text,settlement,address)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (rid, DEMO_IDS["resident"], DEMO_ORG if rank > 0 else None,
                 DEMO_IDS["technician"] if rank > 1 else None, iid, status, category,
                 review, created, created, text, settlement, address),
            )
            stages = [
                ("resident", "Өтініш тіркелді."),
                ("operator", "Өтініш мекемеге жолданды."),
                ("dispatcher", "Жөндеу маманы тағайындалды."),
                ("technician", "Жөндеу аяқталды. Ақау орнында тексерілді."),
                ("dispatcher", "Жөндеу нәтижесі 109 операторына жіберілді."),
                ("operator", "Жолдағы шұңқыр жөнделді. Хабарыңызға рақмет."),
            ]
            for step, (role, comment) in enumerate(stages[:rank + 1]):
                db.execute(
                    """INSERT INTO request_history
                       (request_id,author_id,author_role,action,from_status,to_status,
                        occurred_at,comment,visible_to_resident)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (rid, DEMO_IDS[role], role, "status_changed" if step else "request_created",
                     storage.STATUSES[step - 1] if step else None, storage.STATUSES[step],
                     (start + timedelta(hours=step)).isoformat(timespec="seconds"), comment,
                     int(step == 0 or step == 5)),
                )
        db.execute("INSERT INTO demo_seed VALUES (1)")
