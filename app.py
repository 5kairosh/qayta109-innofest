"""QAYTA 109 · Streamlit demonstration for INNOFEST."""

from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

import demo
import storage
import workflow
from analysis import classify_text
from atlas import CENTRES, centres, map_image
from directory import get_area_summary

ROLES = {
    "resident": "Тұрғын", "operator": "109 операторы",
    "dispatcher": "Мекеме диспетчері", "technician": "Жөндеу маманы",
}
STATUS = {
    "new": "Тіркелді", "sent_to_org": "Мекемеге жолданды", "assigned": "Маманға берілді",
    "repair_reported": "Жөндеу есебі дайын", "returned_to_109": "109-ға қайтарылды",
    "resolved": "Шешілді", "review": "Қайта тексеру қажет",
}
CATEGORIES = {
    "water": "Сумен жабдықтау", "electricity": "Электрмен жабдықтау",
    "lighting": "Көше жарығы", "road": "Жол жабыны", "waste": "Қалдықтарды шығару",
    "heating": "Жылумен жабдықтау", "other": "Басқа",
}
NAV = ("Жедел орталық", "Қала картасы", "Мәселе тарихы")
DEMO_NAMES = {
    "resident": "Өтініш жіберу және жауапты қарау",
    "operator": "Санатты, картаны және қайталануды қарау",
    "dispatcher": "Маман тағайындау және есепті қайтару",
    "technician": "Тапсырманы ашу және есеп беру",
}
TZ = ZoneInfo("Asia/Almaty")


def show_date(value):
    return datetime.fromisoformat(value).astimezone(TZ).strftime("%d.%m.%Y · %H:%M")


def req_code(row):
    return "#" + row["request_id"][:8].upper()


def badge(row):
    status = "review" if row.get("review_required") else row["status"]
    return f'<span class="badge {status}">{STATUS[status]}</span>'


def flash(message):
    st.session_state.flash = message
    st.rerun()


def header(account=None):
    with st.container(key="masthead"):
        left, right = st.columns([4, 1], vertical_alignment="center")
        with left:
            st.html('<div class="wordmark">QAYTA <b>109</b><span>ҚЫЗЫЛОРДА ОБЛЫСЫ</span></div>')
        with right:
            if account and st.button("Шығу", key="logout", width="stretch"):
                st.session_state.clear()
                st.rerun()


def intro(kicker, title, subtitle=""):
    secondary = f'<p>{escape(subtitle)}</p>' if subtitle else ""
    st.html(f'<div class="page-title"><small>{escape(kicker)}</small>'
            f'<h1>{escape(title)}</h1>{secondary}</div>')


def login():
    header()
    accent, right = st.columns([1.55, 1], gap="large", vertical_alignment="center")
    with accent:
        intro("ҚАЛАЛЫҚ ӨТІНІШТЕР", "Ақаудың жолын бақыла.",
              "Өтініш тіркелген сәттен бастап жөндеу нәтижесіне дейін.")
        st.image(map_image(dark=True), width="stretch")
    with right:
        with st.container(key="login_box", border=True):
            st.subheader("Жүйеге кіру")
            with st.form("login", border=False):
                username = st.text_input("Пайдаланушы аты", max_chars=60)
                password = st.text_input("Құпиясөз", type="password", max_chars=128)
                if st.form_submit_button("Кіру", type="primary", width="stretch"):
                    account = storage.verify_password(username.strip(), password)
                    if account:
                        st.session_state.account = account
                        st.rerun()
                    st.error("Пайдаланушы аты немесе құпиясөз қате.")
            with st.expander("Демо аккаунттар"):
                st.caption("Барлық демо аккаунттың құпиясөзі")
                st.code(demo.DEMO_PASSWORD, language=None)
                for role, info in DEMO_NAMES.items():
                    st.markdown(f"`demo-{role}` · {ROLES[role]}")
                    st.caption(info)
    st.caption("INNOFEST 2026 · AI Software  |  Синтетикалық деректермен жұмыс істейтін прототип")


def timeline(events, internal=False, multi=False):
    lines = []
    for item in events:
        status = item["to_status"]
        title = ("Қайталану расталды" if item.get("action") == "reopened_confirmed"
                 else STATUS.get(status, "Оқиға тіркелді"))
        if multi and item.get("action") == "request_created":
            title = "Хабар тіркелді"
        detail = escape(item["comment"]) if internal and item.get("comment") else ""
        source = f' · {escape(req_code(item))}' if multi else ""
        lines.append(
            f'<li><time>{show_date(item["occurred_at"])}{source}</time>'
            f'<strong>{title}</strong>{f"<p>{detail}</p>" if detail else ""}</li>'
        )
    if lines:
        st.html('<ol class="timeline">' + "".join(lines) + "</ol>")


def request_header(item):
    st.html(f'<div class="ticket"><div class="ticket-line"><code>{req_code(item)}</code>'
            f'{badge(item)}</div><h2>{escape(item["text"] or "Өтініш")}</h2>'
            f'<p>{escape(item["settlement"])} · {escape(item["address"])}</p></div>')


def choose_request(rows, key):
    if not rows:
        st.info("Бұл тізімде әзірге өтініш жоқ.")
        return None
    ids = {item["request_id"]: item for item in rows}
    return st.radio(
        "Өтініштер тізімі", list(ids), key=key, label_visibility="collapsed",
        format_func=lambda rid: f'{req_code(ids[rid])}  ·  {ids[rid]["text"][:72]}',
    )


def action(account, item):
    role, actor = account["role"], account["account_id"]
    rid = item["request_id"]
    if role == "operator" and item["review_required"]:
        st.warning("Осы мекенжайдағы ұқсас ақау бұрын шешілген. Мәселені қайта ашу үшін қайталануды растаңыз.")
        if st.button("Қайталануды растау", key=f"confirm_{rid}", type="primary"):
            workflow.confirm_reopened(actor, rid)
            flash("Қайталану расталды. Мәселе қайта ашылды.")
        return
    next_action = workflow.ACTIONS.get((role, item["status"]))
    if not next_action:
        return
    next_status, label = next_action
    choices, field, field_label = {}, None, None
    if next_status == "sent_to_org":
        choices = {v["organization_id"]: v["name"] for v in workflow.list_agencies(actor)}
        field, field_label = "organization_id", "Мекеме"
    elif next_status == "assigned":
        choices = {v["account_id"]: v["username"] for v in workflow.list_specialists(actor)}
        field, field_label = "specialist_id", "Маман"
    if field and not choices:
        st.info(f"{field_label} тізімі бос.")
        return
    comment_label = {
        "repair_reported": "Жөндеу есебі", "returned_to_109": "109-ға жіберілетін нәтиже",
        "resolved": "Тұрғынға жауап",
    }.get(next_status, "Қосымша түсініктеме")
    latest = ""
    if next_status in ("returned_to_109", "resolved"):
        previous = item["status"]
        latest = next((event["comment"] for event in reversed(item["history"])
                       if event["to_status"] == previous), "")
        if latest:
            st.caption("Маман есебі" if previous == "repair_reported" else "Мекеме нәтижесі")
            st.info(latest)
    with st.form(f"action_{rid}_{next_status}", border=False):
        selected = st.selectbox(field_label, list(choices),
                                format_func=choices.__getitem__) if field else None
        comment = st.text_area(comment_label, value=latest, max_chars=1500)
        if st.form_submit_button(label, type="primary"):
            target = {field: selected} if field else {}
            default_note = {
                "sent_to_org": "Өтініш мекемеге жолданды.",
                "assigned": "Жөндеу маманы тағайындалды.",
            }.get(next_status, "")
            workflow.transition_request(actor, rid, next_status, comment.strip() or default_note, **target)
            flash(STATUS[next_status])


def resident(account, rows):
    actor = account["account_id"]
    intro("ТҰРҒЫН КАБИНЕТІ", "Менің өтініштерім",
          "Өтініштің мәртебесін және 109 қызметінің жауабын қараңыз.")
    main, form = st.columns([1.55, 1], gap="large")
    with main:
        rid = choose_request(rows, "resident_queue")
        if rid:
            item = workflow.get_request(actor, rid)
            with st.container(border=True):
                request_header(item)
                if item["reply"]:
                    st.html(f'<div class="reply"><small>109 ЖАУАБЫ</small><p>{escape(item["reply"])}</p></div>')
                st.markdown("**Өтініштің барысы**")
                timeline(item["history"])
    with form:
        with st.form("new_request"):
            st.subheader("Жаңа өтініш")
            settlement = st.selectbox("Елді мекен", sorted(set(centres()) | set(CENTRES)),
                                      index=None, placeholder="Елді мекенді таңдаңыз")
            address = st.text_input("Мекенжай", max_chars=180)
            description = st.text_area("Ақаудың сипаттамасы", max_chars=1500)
            st.caption("Демо үшін шартты мекенжай қолданыңыз.")
            if st.form_submit_button("Өтініш жіберу", type="primary", width="stretch"):
                rid = workflow.create_request(actor, description, settlement or "", address)
                flash(f"Өтініш тіркелді · {req_code({'request_id': rid})}")


def issue_panel(actor, item):
    passport, related, events = workflow.issue_history(actor, item["issue_id"])
    st.markdown("**Бір ақауға тиесілі хабарлар**")
    labels = " · ".join(req_code(report) for report in related)
    st.caption(f"{len(related)} хабар · {labels}")
    if passport["is_reopened"]:
        st.success("Мәселені оператор қайта ашты.")
    elif passport["review_required"]:
        st.warning("Бұрынғы жөндеу аяқталған. Жаңа хабар оператордың шешімін күтіп тұр.")
    timeline(events, internal=False, multi=True)


def queue_table(rows, key):
    if not rows:
        st.info("Бұл тізімде әзірге өтініш жоқ.")
        return None
    ids = [row["request_id"] for row in rows]
    rid = st.selectbox("Өтінішті ашу", ids, key=f"{key}_ticket",
                       format_func=lambda value: req_code({"request_id": value}))
    html = []
    for row in rows:
        active = ' class="selected"' if row["request_id"] == rid else ""
        html.append(f'<tr{active}><td><code>{req_code(row)}</code></td>'
                    f'<td>{escape(row["settlement"])}<small>{escape(row["text"][:64])}</small></td>'
                    f'<td>{badge(row)}</td><td>{show_date(row["created_at"])}</td></tr>')
    st.html('<div class="queue-scroll"><table class="queue-table"><thead><tr>'
            '<th>№</th><th>Өтініш / елді мекен</th><th>Мәртебе</th><th>Тіркелген уақыт</th>'
            '</tr></thead><tbody>' + "".join(html) + '</tbody></table></div>')
    return rid


def operator_queue(account, rows):
    actor = account["account_id"]
    intro("109 ОПЕРАТОРЫ", "Жедел орталық", "Өтінішті қабылдаудан жабуға дейінгі жұмыс барысы.")
    stage = st.segmented_control("Кезек", ["Қайта тексеру", "Жаңа", "Мекемеде", "109-ға қайтқан", "Жабылған"],
                                 default="Қайта тексеру")
    selected = {
        "Қайта тексеру": lambda row: row["review_required"],
        "Жаңа": lambda row: row["status"] == "new" and not row["review_required"],
        "Мекемеде": lambda row: row["status"] in {"sent_to_org", "assigned", "repair_reported"},
        "109-ға қайтқан": lambda row: row["status"] == "returned_to_109",
        "Жабылған": lambda row: row["status"] == "resolved",
    }.get(stage, lambda row: True)
    left, map_panel = st.columns([2.15, 1], gap="medium")
    with left, st.container(border=True):
        st.subheader("Өтініштер")
        visible = [row for row in rows if selected(row)]
        st.caption(f"{len(visible)} өтініш")
        rid = queue_table(visible, f"operator_{stage}")
    item = workflow.get_request(actor, rid) if rid else None
    with map_panel, st.container(border=True):
        st.subheader("Карта")
        place = item["settlement"] if item else ""
        st.image(map_image(selected=place, dark=True,
                           recurring=(place,) if item and item["review_required"] else ()),
                 width="stretch")
        st.caption(f"{place} · сызба карта" if place else "Қызылорда облысы · сызба карта")
    if not item:
        return
    detail, history = st.columns([1.25, 1], gap="medium")
    with detail, st.container(border=True):
        st.subheader("Мәселе паспорты")
        request_header(item)
        prediction = classify_text(item["text"])
        st.markdown(f'**ЖИ ұсынған санат** · {CATEGORIES.get(item["ai_category"], "Басқа")}')
        st.caption(f'Үлгімен ұқсастық: {prediction["confidence"]:.0%}.')
        if prediction["needs_review"]:
            st.caption("Санатты қолмен тексеріңіз.")
        action(account, item)
    with history, st.container(border=True):
        st.subheader("Хронология")
        issue_panel(actor, item)
        with st.expander("Өтініштің әрекеттер тарихы"):
            timeline(item["history"], internal=True)


def city_map(rows):
    intro("ҚЫЗЫЛОРДА ОБЛЫСЫ", "Қала картасы",
          "Елді мекендер бойынша өтініштер мен мәселе паспорттары.")
    if not rows:
        st.info("Картаға түсірілетін өтініш әзірге жоқ.")
        return
    passports = storage.get_issue_passports()
    count = passports.groupby("settlement").size().to_dict()
    names = sorted(count, key=lambda name: (name != demo.SETTLEMENT, name))
    filters, graphic = st.columns([1, 2.65], gap="large")
    with filters:
        settlement = st.selectbox("Елді мекен", names)
        summary = get_area_summary(passports, settlement)
        for label, key in [("Мәселе", "total_issues"), ("Ашық", "open_issues"),
                           ("Қайта ашылған", "reopened_issues")]:
            st.metric(label, summary[key])
    with graphic:
        recurrent = passports.loc[passports["is_reopened"].astype(bool) |
                                  passports["review_required"].astype(bool), "settlement"]
        st.image(map_image(tuple(sorted(count.items())), settlement, dark=True,
                           recurring=tuple(sorted(set(recurrent)))), width="stretch")
        if settlement not in CENTRES:
            st.caption("Бұл елді мекеннің сызбадағы нүктесі белгіленбеген.")
        place = [row for row in rows if row["settlement"] == settlement]
        review = sum(bool(row["review_required"]) for row in place)
        st.caption(f"Хабар саны — {len(place)} · Қайта тексеру қажет — {review}")
        if summary["top_categories"]:
            st.caption("Жиі кездесетін санаттар")
            breakdown = passports.loc[passports["settlement"] == settlement, "category"].value_counts()
            st.write(" · ".join(f"{CATEGORIES.get(key, 'Басқа')} ({value})"
                                for key, value in breakdown.head(3).items()))
        st.dataframe([{"Өтініш": req_code(row), "Мекенжай": row["address"],
                       "Мәртебе": STATUS["review" if row["review_required"] else row["status"]]}
                      for row in place], hide_index=True, width="stretch")


def case_history(account, rows):
    intro("МӘСЕЛЕ ПАСПОРТЫ", "Мәселе тарихы", "Бір ақауға қатысты барлық хабар мен жөндеу оқиғасы.")
    by_issue = {}
    ordered = sorted(rows, key=lambda row: (bool(row["review_required"]), row["created_at"]), reverse=True)
    for row in ordered:
        by_issue.setdefault(row["issue_id"], row)
    index, content = st.columns([1, 1.85], gap="large")
    with index:
        rid = choose_request(list(by_issue.values()), "issue_queue")
    if rid:
        with content, st.container(border=True):
            actor = account["account_id"]
            item = workflow.get_request(actor, rid)
            request_header(item)
            issue_panel(actor, item)
            if item["review_required"]:
                action(account, item)


def staff(account, rows):
    role = account["role"]
    is_dispatcher = role == "dispatcher"
    subtitle = ("Қалалық инфрақұрылым қызметі · демо" if is_dispatcher
                else "Сізге тағайындалған тапсырмалар")
    intro("МЕКЕМЕ КАБИНЕТІ", ROLES[role], subtitle)
    options = ({"Келген өтініштер": {"sent_to_org"}, "Маман есептері": {"repair_reported"},
                "Өңделген": {"assigned", "returned_to_109", "resolved"}}
               if is_dispatcher else
               {"Менің тапсырмаларым": {"assigned"},
                "Жіберілген есептер": {"repair_reported", "returned_to_109", "resolved"}})
    stage = st.segmented_control("Кезек", list(options), default=next(iter(options)))
    left, right = st.columns([1, 1.7], gap="large")
    with left:
        rid = choose_request([row for row in rows if row["status"] in options.get(stage, set())],
                             f"staff_{role}_{stage}")
    if rid:
        with right, st.container(border=True):
            item = workflow.get_request(account["account_id"], rid)
            request_header(item)
            action(account, item)
            with st.expander("Әрекеттер тарихы"):
                timeline(item["history"], internal=True)


@st.cache_resource
def initialize(path):
    demo.initialize(path)
    return path


def main():
    st.set_page_config(page_title="QAYTA 109", page_icon="📍", layout="wide")
    st.html(Path(__file__).with_name("style.css"))
    initialize(storage.DEFAULT_DB_PATH)
    account = st.session_state.get("account")
    if not account:
        login()
        return
    header(account)
    if message := st.session_state.pop("flash", None):
        st.success(message)
    try:
        actor = account["account_id"]
        rows = workflow.list_requests(actor)
        if account["role"] == "operator":
            with st.sidebar:
                st.markdown("### QAYTA 109")
                page = st.radio("Оператор бөлімдері", NAV, label_visibility="collapsed", key="operator_nav")
            if page == NAV[1]:
                city_map(rows)
            elif page == NAV[2]:
                case_history(account, rows)
            else:
                operator_queue(account, rows)
        elif account["role"] == "resident":
            resident(account, rows)
        else:
            staff(account, rows)
    except (ValueError, PermissionError) as exc:
        st.error(str(exc))
    st.caption("QAYTA 109 · INNOFEST 2026 · Синтетикалық демо деректер")


if __name__ == "__main__":
    main()
