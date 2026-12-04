"""Permissions and public views for the shared QAYTA 109 database."""
from contextlib import closing
from uuid import uuid4

import storage
from analysis import classify_text
from issues import find_matching_issue

ACTIONS = {
    ("operator", "new"): ("sent_to_org", "Мекемеге жолдау"),
    ("dispatcher", "sent_to_org"): ("assigned", "Маманға беру"),
    ("technician", "assigned"): ("repair_reported", "Жөндеу есебін жіберу"),
    ("dispatcher", "repair_reported"): ("returned_to_109", "109-ға қайтару"),
    ("operator", "returned_to_109"): ("resolved", "Жауап беріп жабу"),
}

_SCOPE = {
    "resident": "r.resident_id = :account_id",
    "operator": "1 = 1",
    "dispatcher": "r.organization_id = :organization_id",
    "technician": "r.organization_id = :organization_id AND r.specialist_id = :account_id",
}


def _actor(db, account_id):
    row = db.execute(
        """SELECT account_id, role, organization_id FROM accounts
           WHERE account_id = ? AND is_active = 1""",
        (account_id,),
    ).fetchone()
    if row is None:
        raise PermissionError("Белсенді аккаунт қажет.")
    return dict(row)


def _read(db, actor, request_id=None):
    scope = _SCOPE[actor["role"]]
    params = dict(actor, request_id=request_id)
    return db.execute(
        f"""SELECT r.* FROM requests AS r WHERE ({scope})
            AND (:request_id IS NULL OR r.request_id = :request_id)
            ORDER BY r.created_at DESC, r.request_id DESC""",
        params,
    ).fetchall()


def _request_view(db, actor, row):
    if actor["role"] != "resident":
        return dict(row)
    reply = db.execute(
        """SELECT comment FROM request_history
           WHERE request_id = ? AND visible_to_resident = 1
             AND author_role = 'operator' AND to_status = 'resolved'
           ORDER BY history_id DESC LIMIT 1""",
        (row["request_id"],),
    ).fetchone()
    return {
        "request_id": row["request_id"],
        "status": row["status"],
        "settlement": row["settlement"],
        "address": row["address"],
        "text": row["text"],
        "created_at": row["created_at"],
        "reply": reply["comment"] if reply else None,
    }


def list_requests(account_id, db_path=storage.DEFAULT_DB_PATH):
    with closing(storage._connect(db_path)) as db:
        actor = _actor(db, account_id)
        return [_request_view(db, actor, row) for row in _read(db, actor)]


def get_request(account_id, request_id, db_path=storage.DEFAULT_DB_PATH):
    with closing(storage._connect(db_path)) as db:
        actor = _actor(db, account_id)
        rows = _read(db, actor, request_id)
        if not rows:
            raise PermissionError("Өтініш қолжетімсіз.")
        result = _request_view(db, actor, rows[0])
        resident = actor["role"] == "resident"
        history = db.execute(
            """SELECT * FROM request_history WHERE request_id=?
               ORDER BY occurred_at,history_id""", (request_id,),
        ).fetchall()
        if resident:
            result["history"] = [
                {"to_status": row["to_status"], "occurred_at": row["occurred_at"]}
                for row in history
                if row["action"] in ("request_created", "status_changed")
            ]
        else:
            result["history"] = [dict(row) for row in history]
        return result


def list_agencies(account_id, db_path=storage.DEFAULT_DB_PATH):
    with closing(storage._connect(db_path)) as db:
        if _actor(db, account_id)["role"] != "operator":
            raise PermissionError("Мекемені оператор таңдайды.")
        return [dict(row) for row in db.execute(
            "SELECT organization_id, name FROM organizations ORDER BY name"
        )]


def list_specialists(account_id, db_path=storage.DEFAULT_DB_PATH):
    with closing(storage._connect(db_path)) as db:
        actor = _actor(db, account_id)
        if actor["role"] != "dispatcher":
            raise PermissionError("Маманды диспетчер таңдайды.")
        return [dict(row) for row in db.execute(
            """SELECT account_id, username FROM accounts
               WHERE role = 'technician' AND organization_id = ? AND is_active = 1
               ORDER BY username""",
            (actor["organization_id"],),
        )]


def create_request(account_id, text, settlement, address, db_path=storage.DEFAULT_DB_PATH):
    text, settlement, address = (value.strip() for value in (text, settlement, address))
    if not all((text, settlement, address)):
        raise ValueError("Елді мекенді, мекенжайды және өтініш мәтінін толтыр.")
    if len(text) > 1500 or len(settlement) > 80 or len(address) > 180:
        raise ValueError("Өтініштегі мәтін тым ұзақ.")
    request_id = uuid4().hex
    prediction = classify_text(text)
    category = prediction["category"]
    now = storage._now()
    with closing(storage._connect(db_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        actor = _actor(db, account_id)
        if actor["role"] != "resident":
            raise PermissionError("Өтінішті тұрғын тіркейді.")
        candidates = db.execute(
            """SELECT r.issue_id, r.settlement, r.address, r.ai_category, r.text
               FROM requests r WHERE r.ai_category = ?""", (category,)
        ).fetchall()
        issue_id = None
        if prediction["message_type"] == "issue":
            issue_id = find_matching_issue(text, settlement, address, category, candidates)
        review_required = False
        if issue_id:
            passport = db.execute(
                "SELECT current_status FROM issue_passports WHERE issue_id=?", (issue_id,)
            ).fetchone()
            review_required = passport["current_status"] == "resolved"
            if review_required:
                db.execute(
                    "UPDATE issue_passports SET review_required=1,updated_at=? WHERE issue_id=?",
                    (now, issue_id),
                )
        else:
            issue_id = uuid4().hex
            db.execute(
                """INSERT INTO issue_passports
                   (issue_id, settlement, category, current_status, created_at, updated_at)
                   VALUES (?, ?, ?, 'new', ?, ?)""",
                (issue_id, settlement, category, now, now),
            )
        db.execute(
            """INSERT INTO requests
               (request_id, resident_id, issue_id, status, ai_category, review_required,
                created_at, updated_at, text, settlement, address)
               VALUES (?, ?, ?, 'new', ?, ?, ?, ?, ?, ?, ?)""",
            (request_id, account_id, issue_id, category, int(review_required),
             now, now, text, settlement, address),
        )
        db.execute(
            """INSERT INTO request_history
               (request_id, author_id, author_role, action, to_status, occurred_at, comment)
               VALUES (?, ?, 'resident', 'request_created', 'new', ?, ?)""",
            (request_id, account_id, now, "Өтініш тіркелді."),
        )
    return request_id


def transition_request(account_id, request_id, new_status, comment, *,
                       organization_id=None, specialist_id=None, db_path=storage.DEFAULT_DB_PATH):
    comment = comment.strip()
    if not comment or len(comment) > 1500:
        raise ValueError("Түсініктеме немесе жауап 1–1500 таңбадан тұруы керек.")
    with closing(storage._connect(db_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        actor = _actor(db, account_id)
        rows = _read(db, actor, request_id)
        if not rows or ACTIONS.get((actor["role"], rows[0]["status"]), (None,))[0] != new_status:
            raise PermissionError("Бұл әрекетке рұқсат жоқ.")
        if rows[0]["review_required"]:
            raise ValueError("Алдымен мәселенің қайталанғанын растаңыз.")
        return storage._record_status_change(
            db, request_id, new_status, account_id, comment, new_status == "resolved",
            organization_id, specialist_id,
        )


def confirm_reopened(account_id, request_id, db_path=storage.DEFAULT_DB_PATH):
    with closing(storage._connect(db_path)) as db:
        if _actor(db, account_id)["role"] != "operator":
            raise PermissionError("Қайталануды оператор растайды.")
    request = get_request(account_id, request_id, db_path)
    if not request.get("review_required"):
        raise ValueError("Өтініш қайта тексеру кезегінде жоқ.")
    return storage.confirm_reopened_issue(
        request["issue_id"], account_id, "Оператор мәселенің қайталанғанын растады.", db_path
    )


def issue_history(account_id, issue_id, db_path=storage.DEFAULT_DB_PATH):
    """Read the operator's linked issue and its events across reports."""
    with closing(storage._connect(db_path)) as db:
        if _actor(db, account_id)["role"] != "operator":
            raise PermissionError("Мәселе паспорты операторға қолжетімді.")
        issue = db.execute("SELECT * FROM issue_passports WHERE issue_id=?", (issue_id,)).fetchone()
        if issue is None:
            raise ValueError("Мәселе паспорты табылмады.")
        reports = db.execute(
            "SELECT * FROM requests WHERE issue_id=? ORDER BY created_at, request_id", (issue_id,)
        ).fetchall()
        events = db.execute(
            """SELECT h.* FROM request_history h JOIN requests r USING(request_id)
               WHERE r.issue_id=? ORDER BY h.occurred_at,h.history_id""", (issue_id,)
        ).fetchall()
        return dict(issue), [dict(row) for row in reports], [dict(row) for row in events]


if __name__ == "__main__":
    accounts = storage.seed_demo_accounts()
    for account in accounts:
        print(account["role"], account["username"], account["temporary_password"])
    if not accounts:
        print("Демо аккаунттар жасалған. Бастапқы құпиясөздер тек жасалған сәтте көрсетіледі.")
