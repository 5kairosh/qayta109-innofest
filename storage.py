"""QAYTA 109: ортақ SQLite сақтау қабаты.

Рөлдер: resident, operator, dispatcher, technician.
Құпиясөздер PBKDF2-HMAC-SHA256 + жеке salt түрінде сақталады.
Бар дерекқорға жаңа бағандар CREATE/ALTER арқылы қосылады; кестелер тазаланбайды.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

DEFAULT_DB_PATH = os.environ.get("QAYTA109_DB_PATH", str(Path(__file__).with_name("qayta109_demo.sqlite3")))
PASSWORD_ITERATIONS = 310_000
ROLES = {"resident", "operator", "dispatcher", "technician"}
STATUSES = (
    "new", "sent_to_org", "assigned", "repair_reported",
    "returned_to_109", "resolved",
)
ALLOWED_TRANSITIONS = {
    "new": {"sent_to_org"},
    "sent_to_org": {"assigned"},
    "assigned": {"repair_reported"},
    "repair_reported": {"returned_to_109"},
    "returned_to_109": {"assigned", "resolved"},
    "resolved": set(),
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _connect(db_path: str = DEFAULT_DB_PATH) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn


def _password_hash(password: str, salt: bytes | None = None) -> tuple[bytes, bytes]:
    if not isinstance(password, str) or len(password) < 10:
        raise ValueError("Құпиясөз кемінде 10 таңбадан тұруы керек.")
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt, PASSWORD_ITERATIONS
    )
    return salt, digest


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}


def init_db(db_path: str = DEFAULT_DB_PATH) -> str:
    """Кестелерді жасайды және ескі SQLite-қа жаңа бағандарды деректі өшірмей қосады.

    Returns: дерекқор файлының абсолют жолы.
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    with _connect(db_path) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS organizations (
            organization_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            organization_type TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS accounts (
            account_id TEXT PRIMARY KEY,
            username TEXT NOT NULL UNIQUE,
            role TEXT NOT NULL CHECK(role IN ('resident','operator','dispatcher','technician')),
            password_salt BLOB,
            password_hash BLOB,
            is_active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL,
            organization_id TEXT REFERENCES organizations(organization_id)
        );
        CREATE TABLE IF NOT EXISTS issue_passports (
            issue_id TEXT PRIMARY KEY,
            settlement TEXT NOT NULL,
            category TEXT NOT NULL,
            current_status TEXT NOT NULL,
            is_reopened INTEGER NOT NULL DEFAULT 0,
            review_required INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS requests (
            request_id TEXT PRIMARY KEY,
            resident_id TEXT NOT NULL REFERENCES accounts(account_id),
            organization_id TEXT REFERENCES organizations(organization_id),
            specialist_id TEXT REFERENCES accounts(account_id),
            issue_id TEXT NOT NULL REFERENCES issue_passports(issue_id),
            status TEXT NOT NULL CHECK(status IN
              ('new','sent_to_org','assigned','repair_reported','returned_to_109','resolved')),
            ai_category TEXT NOT NULL,
            review_required INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            "text" TEXT NOT NULL DEFAULT '',
            settlement TEXT NOT NULL DEFAULT '',
            address TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS request_history (
            history_id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id TEXT NOT NULL REFERENCES requests(request_id) ON DELETE CASCADE,
            author_id TEXT REFERENCES accounts(account_id),
            author_role TEXT,
            action TEXT NOT NULL,
            from_status TEXT,
            to_status TEXT,
            occurred_at TEXT NOT NULL,
            comment TEXT NOT NULL DEFAULT '',
            visible_to_resident INTEGER NOT NULL DEFAULT 0
              CHECK(visible_to_resident IN (0,1))
        );
        CREATE INDEX IF NOT EXISTS ix_requests_resident ON requests(resident_id);
        CREATE INDEX IF NOT EXISTS ix_requests_org ON requests(organization_id);
        CREATE INDEX IF NOT EXISTS ix_requests_specialist ON requests(specialist_id);
        CREATE INDEX IF NOT EXISTS ix_requests_issue ON requests(issue_id);
        CREATE INDEX IF NOT EXISTS ix_history_request_time
          ON request_history(request_id, occurred_at, history_id);
        """)

        # Idempotent migrations for databases created by earlier QAYTA 109 versions.
        migrations = {
            "accounts": {
                "organization_id": "TEXT REFERENCES organizations(organization_id)"
            },
            "requests": {
                "text": """TEXT NOT NULL DEFAULT ''""",
                "settlement": "TEXT NOT NULL DEFAULT ''",
                "address": "TEXT NOT NULL DEFAULT ''",
                "review_required": "INTEGER NOT NULL DEFAULT 0",
            },
            "issue_passports": {
                "review_required": "INTEGER NOT NULL DEFAULT 0",
                "is_reopened": "INTEGER NOT NULL DEFAULT 0",
            },
        }
        for table, wanted in migrations.items():
            present = _columns(db, table)
            for column, declaration in wanted.items():
                if column not in present:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN "{column}" {declaration}')
        db.execute(
            """INSERT OR IGNORE INTO organizations
               (organization_id,name,organization_type)
               VALUES(?,?,?)""",
            ("org-demo-utilities", "Демо коммуналдық мекеме", "utilities"),
        )
        # Ескі нұсқадағы дәл осы демо аккаунттардың organization_id өрісін толықтыру.
        db.execute(
            """UPDATE accounts SET organization_id=?
               WHERE username IN ('demo-dispatcher','demo-technician')
                 AND organization_id IS NULL""",
            ("org-demo-utilities",),
        )
    return str(Path(db_path).resolve())


def seed_demo_accounts(db_path: str = DEFAULT_DB_PATH) -> list[dict]:
    """Төрт рөлге бір аккаунттан idempotent жасайды.

    Returns: тек осы шақыруда жаңадан жасалған аккаунттардың бір реттік
    temporary_password мәндері. Қайта шақырғанда бос тізім қайтарады.
    """
    init_db(db_path)
    result = []
    org_id = "org-demo-utilities"
    seeds = [
        ("acct-resident-demo", "demo-resident", "resident", None),
        ("acct-operator-demo", "demo-operator", "operator", None),
        ("acct-dispatcher-demo", "demo-dispatcher", "dispatcher", org_id),
        ("acct-technician-demo", "demo-technician", "technician", org_id),
    ]
    with _connect(db_path) as db:
        for account_id, username, role, organization_id in seeds:
            if db.execute(
                "SELECT 1 FROM accounts WHERE account_id=? OR username=?",
                (account_id, username),
            ).fetchone():
                continue
            password = secrets.token_urlsafe(16)
            salt, digest = _password_hash(password)
            db.execute(
                """INSERT INTO accounts
                   (account_id,username,role,password_salt,password_hash,
                    is_active,created_at,organization_id)
                   VALUES(?,?,?,?,?,1,?,?)""",
                (account_id, username, role, salt, digest, _now(), organization_id),
            )
            result.append({
                "account_id": account_id, "username": username,
                "role": role, "organization_id": organization_id,
                "temporary_password": password,
            })
    return result


def verify_password(username: str, password: str,
                    db_path: str = DEFAULT_DB_PATH) -> Optional[dict]:
    """Сәтті кірсе account_id/username/role/organization_id; қате парольде None."""
    if not isinstance(password, str) or len(password) < 10:
        return None
    with _connect(db_path) as db:
        row = db.execute(
            """SELECT account_id,username,role,organization_id,password_salt,
                      password_hash,is_active
               FROM accounts WHERE username=?""", (username,)
        ).fetchone()
    if (not row or not row["is_active"] or row["password_salt"] is None
            or row["password_hash"] is None):
        return None
    try:
        _, candidate = _password_hash(password, bytes(row["password_salt"]))
    except (TypeError, ValueError):
        return None
    if not hmac.compare_digest(candidate, bytes(row["password_hash"])):
        return None
    return {key: row[key] for key in
            ("account_id", "username", "role", "organization_id")}


def set_password(account_id: str, new_password: str,
                 db_path: str = DEFAULT_DB_PATH) -> bool:
    """Құпиясөз хэшін жаңартады; аккаунт табылса True, әйтпесе False."""
    salt, digest = _password_hash(new_password)
    with _connect(db_path) as db:
        cur = db.execute(
            """UPDATE accounts SET password_salt=?,password_hash=?
               WHERE account_id=?""", (salt, digest, account_id)
        )
    return cur.rowcount == 1


def create_issue_passport(issue_id: str, settlement: str, category: str,
                          current_status: str = "new",
                          is_reopened: bool = False,
                          db_path: str = DEFAULT_DB_PATH) -> dict:
    """Паспорт жасайды; issue_id бар болса, бар паспортты өзгертпей қайтарады."""
    if current_status not in STATUSES:
        raise ValueError(f"Белгісіз мәртебе: {current_status}")
    now = _now()
    with _connect(db_path) as db:
        db.execute(
            """INSERT OR IGNORE INTO issue_passports
               (issue_id,settlement,category,current_status,is_reopened,
                review_required,created_at,updated_at)
               VALUES(?,?,?,?,?,0,?,?)""",
            (issue_id, settlement, category, current_status, int(is_reopened), now, now)
        )
        row = db.execute(
            "SELECT * FROM issue_passports WHERE issue_id=?", (issue_id,)
        ).fetchone()
    return dict(row)


def create_request(
    request_id: str, resident_id: str, issue_id: str, ai_category: str,
    text: str, settlement: str, address: str,
    comment: str = "Өтініш тіркелді.",
    visible_to_resident: bool = True,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    """Тұрғын өтінішін және бастапқы тарихын бір транзакцияда жасайды.

    issue_id паспорты алдын ала create_issue_passport() арқылы тіркелуі керек.
    Егер паспорт бұрын resolved болса, жаңа өтініш review_required=True алады.
    """
    if not all(isinstance(v, str) for v in
               (request_id, resident_id, issue_id, ai_category, text, settlement, address)):
        raise ValueError("Өтініштің мәтін, елді мекен және мекенжай өрістері мәтін болуы керек.")
    now = _now()
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        resident = db.execute(
            "SELECT role FROM accounts WHERE account_id=?", (resident_id,)
        ).fetchone()
        if not resident or resident["role"] != "resident":
            raise ValueError("resident_id resident рөліндегі аккаунт болуы керек.")
        passport = db.execute(
            "SELECT * FROM issue_passports WHERE issue_id=?", (issue_id,)
        ).fetchone()
        if not passport:
            raise ValueError(f"Мәселе паспорты табылмады: {issue_id}")
        needs_review = passport["current_status"] == "resolved"
        if needs_review:
            db.execute(
                """UPDATE issue_passports SET review_required=1,updated_at=?
                   WHERE issue_id=?""", (now, issue_id)
            )
        db.execute(
            """INSERT INTO requests
               (request_id,resident_id,issue_id,status,ai_category,review_required,
                created_at,updated_at,"text",settlement,address)
               VALUES(?,?,?,'new',?,?,?,?,?,?,?)""",
            (request_id, resident_id, issue_id, ai_category, int(needs_review),
             now, now, text, settlement, address)
        )
        db.execute(
            """INSERT INTO request_history
               (request_id,author_id,author_role,action,from_status,to_status,
                occurred_at,comment,visible_to_resident)
               VALUES(?,?,?,'request_created',NULL,'new',?,?,?)""",
            (request_id, resident_id, "resident", now, comment, int(visible_to_resident))
        )
        return dict(db.execute(
            "SELECT * FROM requests WHERE request_id=?", (request_id,)
        ).fetchone())


def _record_status_change(
    db: sqlite3.Connection, request_id: str, new_status: str,
    author_id: str, comment: str, visible_to_resident: bool,
    organization_id: str | None = None, specialist_id: str | None = None,
) -> dict:
    req = db.execute(
        "SELECT * FROM requests WHERE request_id=?", (request_id,)
    ).fetchone()
    if not req:
        raise ValueError(f"Өтініш табылмады: {request_id}")
    author = db.execute(
        "SELECT role FROM accounts WHERE account_id=? AND is_active=1", (author_id,)
    ).fetchone()
    if not author:
        raise ValueError(f"Әрекет авторы табылмады: {author_id}")
    old = req["status"]
    if new_status not in ALLOWED_TRANSITIONS.get(old, set()):
        raise ValueError(f"Рұқсат етілмеген ауысу: {old} -> {new_status}")
    if new_status == "sent_to_org":
        if author["role"] != "operator":
            raise ValueError("Мекемеге өтінішті тек operator жолдайды.")
        if not organization_id:
            raise ValueError("sent_to_org үшін organization_id міндетті.")
        org = db.execute(
            "SELECT 1 FROM organizations WHERE organization_id=?", (organization_id,)
        ).fetchone()
        if not org:
            raise ValueError("Мекеме табылмады.")
    elif organization_id is not None:
        raise ValueError("organization_id тек sent_to_org ауысуында беріледі.")
    if new_status == "assigned":
        if author["role"] != "dispatcher":
            raise ValueError("Маманды тек dispatcher тағайындайды.")
        if not req["organization_id"]:
            raise ValueError("Алдымен өтініш мекемеге жолдануы керек.")
        if not specialist_id:
            raise ValueError("assigned үшін specialist_id міндетті.")
        specialist = db.execute(
            """SELECT role,organization_id FROM accounts
               WHERE account_id=? AND is_active=1""", (specialist_id,)
        ).fetchone()
        if (not specialist or specialist["role"] != "technician"
                or specialist["organization_id"] != req["organization_id"]):
            raise ValueError("Маман осы өтініштің мекемесіне тиесілі technician болуы керек.")
    elif specialist_id is not None:
        raise ValueError("specialist_id тек assigned ауысуында беріледі.")

    now = _now()
    db.execute(
        """UPDATE requests SET status=?,updated_at=?,
             organization_id=COALESCE(?,organization_id),
             specialist_id=COALESCE(?,specialist_id)
           WHERE request_id=?""",
        (new_status, now, organization_id, specialist_id, request_id)
    )
    # Keep a grouped issue open while any non-review report remains active.
    active = {row["status"] for row in db.execute(
        """SELECT status FROM requests WHERE issue_id=? AND review_required=0""",
        (req["issue_id"],),
    )}
    issue_status = next((state for state in STATUSES[:-1] if state in active), "resolved")
    db.execute(
        """UPDATE issue_passports SET current_status=?,updated_at=?
           WHERE issue_id=?""", (issue_status, now, req["issue_id"])
    )
    cur = db.execute(
        """INSERT INTO request_history
           (request_id,author_id,author_role,action,from_status,to_status,
            occurred_at,comment,visible_to_resident)
           VALUES(?,?,?,'status_changed',?,?,?,?,?)""",
        (request_id, author_id, author["role"], old, new_status, now,
         comment, int(visible_to_resident))
    )
    updated = dict(db.execute(
        "SELECT * FROM requests WHERE request_id=?", (request_id,)
    ).fetchone())
    return {"request": updated, "history_id": cur.lastrowid}


def transition_request_with_history(
    request_id: str, new_status: str, author_id: str, comment: str,
    visible_to_resident: bool = False,
    organization_id: str | None = None, specialist_id: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    """Мәртебе ауысуы + қажет ID + тарихты атомарлық түрде сақтайды.

    sent_to_org кезінде organization_id, assigned кезінде specialist_id беріңіз.
    """
    if new_status not in STATUSES:
        raise ValueError(f"Белгісіз мәртебе: {new_status}")
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        return _record_status_change(
            db, request_id, new_status, author_id, comment, visible_to_resident,
            organization_id, specialist_id
        )


def send_request_to_org(
    request_id: str, organization_id: str, author_id: str, comment: str,
    visible_to_resident: bool = True, db_path: str = DEFAULT_DB_PATH,
) -> dict:
    """Оператор өтінішті мекемеге жолдайды; мәртебе, organization_id, тарих бірге сақталады."""
    return transition_request_with_history(
        request_id, "sent_to_org", author_id, comment, visible_to_resident,
        organization_id=organization_id, db_path=db_path
    )


def assign_specialist(
    request_id: str, specialist_id: str, author_id: str, comment: str,
    visible_to_resident: bool = True, db_path: str = DEFAULT_DB_PATH,
) -> dict:
    """Диспетчер сол мекемеге тиесілі маманды тағайындайды; мәртебе, ID, тарих бірге сақталады."""
    return transition_request_with_history(
        request_id, "assigned", author_id, comment, visible_to_resident,
        specialist_id=specialist_id, db_path=db_path
    )


def list_requests(
    resident_id: str | None = None,
    organization_id: str | None = None,
    specialist_id: str | None = None,
    db_path: str = DEFAULT_DB_PATH,
) -> list[dict]:
    """Өтініштерді берілген resident_id/organization_id/specialist_id сүзгілерімен қайтарады.

    Бірнеше сүзгі берілсе, барлығы AND шартымен қолданылады.
    Сүзгі берілмесе, барлық өтініш қайтады. Құқықты workflow.py тексереді.
    """
    clauses, values = [], []
    for column, value in (
        ("resident_id", resident_id),
        ("organization_id", organization_id),
        ("specialist_id", specialist_id),
    ):
        if value is not None:
            clauses.append(f"{column}=?")
            values.append(value)
    sql = "SELECT * FROM requests"
    if clauses:
        sql += " WHERE " + " AND ".join(clauses)
    sql += " ORDER BY created_at,request_id"
    with _connect(db_path) as db:
        return [dict(row) for row in db.execute(sql, values).fetchall()]


def mark_review_required(
    request_id: str, author_id: str, comment: str,
    visible_to_resident: bool = False, db_path: str = DEFAULT_DB_PATH,
) -> dict:
    """Қайталанған ақауды тексеруге белгілейді; мәртебе мен is_reopened өзгермейді."""
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        req = db.execute(
            "SELECT * FROM requests WHERE request_id=?", (request_id,)
        ).fetchone()
        author = db.execute(
            "SELECT role FROM accounts WHERE account_id=? AND is_active=1", (author_id,)
        ).fetchone()
        if not req or not author:
            raise ValueError("Өтініш немесе автор табылмады.")
        now = _now()
        db.execute(
            "UPDATE requests SET review_required=1,updated_at=? WHERE request_id=?",
            (now, request_id)
        )
        db.execute(
            "UPDATE issue_passports SET review_required=1,updated_at=? WHERE issue_id=?",
            (now, req["issue_id"])
        )
        cur = db.execute(
            """INSERT INTO request_history
               (request_id,author_id,author_role,action,from_status,to_status,
                occurred_at,comment,visible_to_resident)
               VALUES(?,?,?,'review_required',?,?,?,?,?)""",
            (request_id, author_id, author["role"], req["status"], req["status"],
             now, comment, int(visible_to_resident))
        )
        return {
            "request": dict(db.execute(
                "SELECT * FROM requests WHERE request_id=?", (request_id,)
            ).fetchone()),
            "history_id": cur.lastrowid,
        }


def confirm_reopened_issue(
    issue_id: str, author_id: str, comment: str,
    db_path: str = DEFAULT_DB_PATH,
) -> dict:
    """Оператор ғана review_required=True және resolved паспортты қайта аша алады.

    Паспорт new/is_reopened=1/review_required=0 болады. Бұрынғы өтініштер
    мен олардың тарихы жойылмайды. Растау оқиғасы соңғы өтініш тарихына жазылады.
    """
    with _connect(db_path) as db:
        db.execute("BEGIN IMMEDIATE")
        author = db.execute(
            "SELECT role FROM accounts WHERE account_id=? AND is_active=1", (author_id,)
        ).fetchone()
        if not author or author["role"] != "operator":
            raise ValueError("Қайта ашуды тек operator растай алады.")
        passport = db.execute(
            "SELECT * FROM issue_passports WHERE issue_id=?", (issue_id,)
        ).fetchone()
        if not passport:
            raise ValueError(f"Паспорт табылмады: {issue_id}")
        if passport["current_status"] != "resolved" or not passport["review_required"]:
            raise ValueError("Қайта ашу үшін current_status=resolved және review_required=True болуы керек.")
        now = _now()
        db.execute(
            """UPDATE issue_passports
               SET current_status='new',is_reopened=1,review_required=0,updated_at=?
               WHERE issue_id=?""", (now, issue_id)
        )
        # Тек жаңа, қарауға түскен өтініштің жалаушасын түсіреміз.
        pending = db.execute(
            """SELECT request_id,status FROM requests
               WHERE issue_id=? AND review_required=1
               ORDER BY created_at DESC LIMIT 1""", (issue_id,)
        ).fetchone()
        history_id = None
        if pending:
            db.execute(
                "UPDATE requests SET review_required=0,updated_at=? WHERE issue_id=? AND review_required=1",
                (now, issue_id)
            )
            cur = db.execute(
                """INSERT INTO request_history
                   (request_id,author_id,author_role,action,from_status,to_status,
                    occurred_at,comment,visible_to_resident)
                   VALUES(?,?,?,'reopened_confirmed',?,?,?,?,0)""",
                (pending["request_id"], author_id, author["role"],
                 pending["status"], pending["status"], now, comment)
            )
            history_id = cur.lastrowid
        return {
            "issue_id": issue_id, "current_status": "new",
            "is_reopened": True, "review_required": False,
            "history_id": history_id,
        }


def get_request(request_id: str, db_path: str = DEFAULT_DB_PATH) -> Optional[dict]:
    """Өтінішті мәтіні/елді мекені/мекенжайымен қоса қайтарады; жоқ болса None."""
    with _connect(db_path) as db:
        row = db.execute(
            "SELECT * FROM requests WHERE request_id=?", (request_id,)
        ).fetchone()
    return dict(row) if row else None


def get_request_history(
    request_id: str, resident_visible_only: bool = False,
    db_path: str = DEFAULT_DB_PATH,
) -> list[dict]:
    """Тарихты уақыт ретімен береді; resident_visible_only=True болса тек көрінетіндері."""
    sql = "SELECT * FROM request_history WHERE request_id=?"
    if resident_visible_only:
        sql += " AND visible_to_resident=1"
    sql += " ORDER BY occurred_at,history_id"
    with _connect(db_path) as db:
        return [dict(row) for row in db.execute(sql, (request_id,)).fetchall()]


def get_issue_passports(db_path: str = DEFAULT_DB_PATH):
    """directory.get_area_summary() үшін міндетті бағандары бар DataFrame береді.

    Дерекқор әлі жасалмаса, оны инициализациялап, бос кесте схемасын қайтарады.
    """
    import pandas as pd
    init_db(db_path)
    columns = [
        "issue_id", "settlement", "category", "current_status",
        "is_reopened", "review_required",
    ]
    with _connect(db_path) as db:
        rows = db.execute(
            """SELECT issue_id,settlement,category,current_status,is_reopened,review_required
               FROM issue_passports ORDER BY settlement,issue_id"""
        ).fetchall()
    return pd.DataFrame([dict(row) for row in rows], columns=columns)


def get_demo_accounts(db_path: str = DEFAULT_DB_PATH) -> list[dict]:
    """Құпиясөз/хэшті шығармай, аккаунт ID, username, role, organization_id қайтарады."""
    with _connect(db_path) as db:
        rows = db.execute(
            """SELECT account_id,username,role,organization_id,is_active
               FROM accounts ORDER BY role"""
        ).fetchall()
    return [dict(row) for row in rows]
