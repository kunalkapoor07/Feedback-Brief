from collections import Counter
import csv
from dataclasses import asdict, dataclass
import hashlib
import io
import math
import re

from langchain_core.documents import Document
from langchain_core.embeddings import Embeddings
from langchain_core.vectorstores import InMemoryVectorStore

# Synthetic feedback from a fictional invoicing product. People and records are invented.
SAMPLES = [
    ("onboarding", "setup", "The setup checklist never told me I needed admin permission to connect a bank account."),
    ("onboarding", "setup", "I invited a colleague but got stuck waiting for the verification email."),
    ("onboarding", "setup", "The demo workspace let me try invoicing before connecting my bank. That made setup easier."),
    ("onboarding", "setup", "I abandoned setup when the checklist asked for a bank connection before I could see a sample invoice."),
    ("onboarding", "setup", "Admin permission was required to complete setup, but the page only said there was an error."),
    ("reporting", "operations", "The CSV export drops the customer reference column, so I match payments manually in a spreadsheet."),
    ("reporting", "operations", "Monthly report totals include draft invoices. I expected only invoices that were sent."),
    ("reporting", "operations", "CSV exports work for me. The accounting team imports the transaction dates without changes."),
    ("reporting", "operations", "The CSV export uses UTC dates, so my month-end totals shift by a day."),
    ("reporting", "operations", "The dashboard had no date filter for overdue invoices. I exported the list to work around it."),
    ("billing", "payment", "A failed card payment did not explain how to retry with another card."),
    ("billing", "payment", "The payment retry link worked after I changed my card. The receipt arrived immediately."),
    ("billing", "payment", "When I retried payment, the invoice stayed pending even though the card charge showed up."),
    ("billing", "payment", "A receipt never arrived after the second payment attempt."),
    ("billing", "payment", "The billing page shows the amount due, but it doesn't explain the service fee."),
    ("collaboration", "teams", "A viewer could not tell who was supposed to approve an invoice."),
    ("collaboration", "teams", "Invite reminders helped my reviewer find the pending approval."),
    ("collaboration", "teams", "I need a read-only role for external bookkeepers without access to settings."),
    ("collaboration", "teams", "The team activity log clearly showed when my colleague approved the invoice."),
    ("collaboration", "teams", "I tried to resend a workspace invite but couldn't tell whether the original had expired."),
]


@dataclass(frozen=True)
class Ticket:
    id: str
    user: str
    topic: str
    team: str
    text: str
    user_generated: bool = False


TICKETS = tuple(
    Ticket(f"FB-{i:03}", f"U-{6 if i == 9 else i:03}", topic, team, message)
    for i, (topic, team, message) in enumerate(SAMPLES, 1)
)
TOPICS = tuple(dict.fromkeys(ticket.topic for ticket in TICKETS))
STOP = set("a an and are about at by can did do does for from how i in is it me my on or our of the their they to user users was were what when where which who why with say said tell show".split())
ALIASES = {
    "onboarding": "setup", "onboard": "setup", "exports": "export", "exporting": "export",
    "payments": "payment", "paid": "payment", "reports": "report", "reporting": "report",
    "retries": "retry", "retried": "retry", "invitations": "invite", "invited": "invite",
    "permissions": "permission", "invoices": "invoice", "teams": "team",
}


def tokens(text: str) -> list[str]:
    return [ALIASES.get(word, word) for word in re.findall(r"[a-z0-9]+", text.lower()) if word not in STOP]


class LocalEmbeddings(Embeddings):
    """Deterministic normalized word counts. No network or model weights required."""

    dimensions = 1024

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * self.dimensions
        for word, count in Counter(tokens(text)).items():
            digest = hashlib.blake2b(word.encode(), digest_size=4).digest()
            vector[int.from_bytes(digest, "big") % self.dimensions] += 1 + math.log(count)
        norm = math.sqrt(sum(value * value for value in vector)) or 1
        return [value / norm for value in vector]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]


def stats(topic: str = "all", tickets: tuple[Ticket, ...] = TICKETS) -> dict:
    scope = [ticket for ticket in tickets if topic == "all" or ticket.topic == topic]
    topics = tuple(dict.fromkeys(ticket.topic for ticket in scope))
    return {
        "tickets": len(scope),
        "users": len({ticket.user for ticket in scope}),
        "users_generated": sum(ticket.user_generated for ticket in scope),
        "known_users": len({ticket.user for ticket in scope if not ticket.user_generated}),
        "user_count_is_estimate": any(ticket.user_generated for ticket in scope),
        "topics": [
            {"name": name, "tickets": sum(ticket.topic == name for ticket in scope),
             "users": len({ticket.user for ticket in scope if ticket.topic == name})}
            for name in topics
        ],
    }


CSV_LIMIT = 120_000
ROW_LIMIT = 300
REQUIRED_COLUMNS = {"user_id", "topic", "feedback"}
OPTIONAL_COLUMNS = {"feedback_id", "team"}


COLUMN_ALIASES = {
    "user_id": ("user_id", "customer_id", "respondent_id", "contact_id", "account_id", "user", "customer", "respondent", "participant"),
    "topic": ("topic", "category", "theme", "subject", "label", "issue_type", "feedback_category", "product_area"),
    "feedback": ("feedback", "feedback_text", "comment", "comments", "customer_feedback", "customer_review", "review", "response", "message", "description", "text", "ticket_text", "suggestion"),
    "feedback_id": ("feedback_id", "record_id", "response_id", "ticket_id", "review_id", "id"),
    "team": ("team", "department", "business_unit", "group", "segment"),
}


def normalized_header(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", value.casefold()).strip("_")


def _csv_reader(content: str):
    if len(content.encode("utf-8")) > CSV_LIMIT:
        raise ValueError("Use a CSV file of 120 KB or less.")
    return csv.reader(io.StringIO(content.removeprefix("\ufeff"), newline=""), strict=True)


def _read_headers(reader) -> list[str]:
    try:
        headers = [column.strip() for column in next(reader, [])]
    except csv.Error as error:
        raise ValueError("Invalid CSV quoting in header.") from error
    normalized = [normalized_header(column) for column in headers]
    if not headers or any(not name for name in normalized) or len(set(normalized)) != len(normalized):
        raise ValueError("Use non-empty, unique CSV column headers.")
    if len(headers) > 80 or any(len(column) > 120 for column in headers):
        raise ValueError("Use at most 80 columns with column names of at most 120 characters.")
    return headers


def _resolve_mapping(headers: list[str], column_map: dict[str, str] | None) -> dict[str, str]:
    by_normalized = {normalized_header(column): column for column in headers}
    if column_map is not None:
        if not isinstance(column_map, dict) or set(column_map) - set(COLUMN_ALIASES):
            raise ValueError("Map only user_id, topic, feedback, feedback_id and team.")
        mapped = {}
        for key, value in column_map.items():
            if not isinstance(value, str) or normalized_header(value) not in by_normalized:
                raise ValueError(f"Mapped column for {key} does not exist.")
            mapped[key] = by_normalized[normalized_header(value)]
        if len(set(mapped.values())) != len(mapped):
            raise ValueError("Map each field to a different CSV column.")
        return mapped
    mapped = {}
    for key, aliases in COLUMN_ALIASES.items():
        # Prefer canonical names; don't guess when several alternatives match.
        if key in by_normalized:
            mapped[key] = by_normalized[key]
            continue
        candidates = [by_normalized[alias] for alias in aliases if alias in by_normalized]
        if len(candidates) == 1:
            mapped[key] = candidates[0]
    return mapped


def inspect_csv(content: str, column_map: dict[str, str] | None = None) -> dict:
    """Inspect headers without retaining feedback; a mapping may explicitly omit optional metadata."""
    headers = _read_headers(_csv_reader(content))
    mapping = _resolve_mapping(headers, column_map)
    missing = sorted(REQUIRED_COLUMNS - set(mapping))
    generated_users = "user_id" not in mapping
    generated_topics = "topic" not in mapping
    warnings = []
    if generated_users:
        warnings.append("No user_id column selected: generated row identifiers cannot establish unique customer counts.")
    if generated_topics:
        warnings.append("No topic column selected: records use the uncategorized topic; themes are still discovered from feedback.")
    ignored = len(headers) - len(mapping)
    if ignored:
        warnings.append(f"{ignored} unmapped column(s) will be ignored.")
    return {"headers": headers, "suggested_mapping": mapping, "missing_required": missing,
            "warnings": warnings, "generated_users": generated_users, "generated_topics": generated_topics}


def parse_mapping_instruction(instruction: str, headers: list[str]) -> dict[str, str]:
    """Resolve explicit natural-language instructions, using actual header names only.

    Supported forms: 'use Comments as feedback; topic is Category', 'feedback: Comments',
    'map Customer to user_id'. Ambiguous or unsupported clauses are rejected.
    """
    if not instruction.strip() or len(instruction) > 2000:
        raise ValueError("Enter a column mapping instruction of at most 2000 characters.")
    aliases = {alias: key for key, names in COLUMN_ALIASES.items() for alias in names}
    actuals = {normalized_header(name): name for name in headers}
    mapping = {}
    clauses = re.split(r"[;\n]+|\s+and\s+|,\s*(?=(?:use |map |feedback|topic|user_id|team|feedback_id))", instruction.strip(), flags=re.I)
    for clause in clauses:
        clause = re.sub(r"^(?:please\s+)?(?:use|map|set)\s+", "", clause.strip(), flags=re.I)
        match = re.fullmatch(r"(.+?)\s+(?:as|to)\s+(.+)", clause, flags=re.I)
        if match:
            column, field = match.groups()
        else:
            match = re.fullmatch(r"(.+?)\s*(?:=|:|\s+is\s+)\s*(.+)", clause, flags=re.I)
            if not match:
                raise ValueError("Use instructions such as 'Comments as feedback; topic: Category'.")
            field, column = match.groups()
        field = aliases.get(normalized_header(field.strip("\"' \t")))
        canonical = normalized_header(column.strip("\"' \t"))
        if not field or canonical not in actuals:
            raise ValueError("Each instruction must name an existing column and a supported target field.")
        if field in mapping:
            raise ValueError(f"Map {field} only once.")
        mapping[field] = actuals[canonical]
    return _resolve_mapping(headers, mapping)


def parse_csv(content: str, column_map: dict[str, str] | None = None) -> tuple[Ticket, ...]:
    reader = _csv_reader(content)
    rows = []
    ids = set()
    try:
        headers = _read_headers(reader)
        mapping = _resolve_mapping(headers, column_map)
        if "feedback" not in mapping or (column_map is None and not REQUIRED_COLUMNS.issubset(mapping)):
            raise ValueError("Use user_id, topic and feedback columns, or explicitly map your column names. feedback_id and team are optional.")
        for values in reader:
            if not values or (len(values) == 1 and not values[0].strip()):
                continue
            line = reader.line_num
            if len(values) != len(headers):
                raise ValueError(f"Row ending at line {line} has the wrong number of columns.")
            if len(rows) == ROW_LIMIT:
                raise ValueError("Use a CSV with at most 300 feedback records.")
            original = dict(zip(headers, values))
            data = {key: original[column].strip() for key, column in mapping.items()}
            identifier = data.get("feedback_id") or f"CSV-{len(rows) + 1:03}"
            if identifier in ids or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", identifier):
                raise ValueError(f"Line {line}: feedback_id must be unique and use up to 40 letters, numbers, dashes or underscores.")
            topic = data.get("topic", "uncategorized").casefold()
            if not topic or len(topic) > 60 or topic == "all" or any(ord(c) < 32 for c in topic):
                raise ValueError(f"Line {line}: use a topic of 1–60 characters other than 'all'.")
            user_generated = "user_id" not in data
            user = data.get("user_id", f"row-{len(rows) + 1:03}")
            if not 1 <= len(user) <= 80 or not 1 <= len(data["feedback"]) <= 1200:
                raise ValueError(f"Line {line}: user_id requires 1–80 characters and feedback requires 1–1200.")
            if "\x00" in "".join(values) or len(data.get("team", "")) > 80:
                raise ValueError(f"Line {line}: invalid text or team exceeds 80 characters.")
            ids.add(identifier)
            rows.append(Ticket(identifier, user, topic, data.get("team", ""), data["feedback"], user_generated))
    except csv.Error as error:
        raise ValueError(f"Invalid CSV quoting near line {reader.line_num}.") from error
    if not rows:
        raise ValueError("The CSV must contain at least one feedback record.")
    return tuple(rows)


def build_store(tickets: tuple[Ticket, ...]) -> InMemoryVectorStore:
    store = InMemoryVectorStore(LocalEmbeddings())
    store.add_documents([
        Document(id=ticket.id, page_content=f"{ticket.topic} {ticket.team} {ticket.text}", metadata=asdict(ticket))
        for ticket in tickets
    ])
    return store


STORE = build_store(TICKETS)


def retrieve(question: str, topic: str, tickets: tuple[Ticket, ...] = TICKETS) -> list[dict]:
    query = set(tokens(question))
    if not query:
        return []
    store = STORE if tickets is TICKETS else build_store(tickets)
    matches = store.similarity_search_with_score(
        question, k=len(tickets),
        filter=lambda doc: topic == "all" or doc.metadata["topic"] == topic,
    )
    return [
        doc.metadata for doc, score in matches
        if score >= 0.14 and query.intersection(tokens(doc.page_content))
    ][:4]



def overview_sources(topic: str, tickets: tuple[Ticket, ...] = TICKETS, limit: int = 12) -> list[dict]:
    """Take a deterministic topic-balanced sample; never imply statistical representativeness."""
    groups = {}
    for ticket in tickets:
        if topic == "all" or ticket.topic == topic:
            groups.setdefault(ticket.topic, []).append(ticket)
    picked = []
    while len(picked) < limit and any(groups.values()):
        for group in groups.values():
            if group and len(picked) < limit:
                picked.append(asdict(group.pop(0)))
    return picked
