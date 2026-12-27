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


def parse_csv(content: str) -> tuple[Ticket, ...]:
    if len(content.encode("utf-8")) > CSV_LIMIT:
        raise ValueError("Use a CSV file of 120 KB or less.")
    reader = csv.reader(io.StringIO(content.removeprefix("\ufeff"), newline=""), strict=True)
    rows = []
    ids = set()
    try:
        headers = [column.strip().lower() for column in next(reader, [])]
        if (len(headers) != len(set(headers)) or not REQUIRED_COLUMNS.issubset(headers)
                or not set(headers).issubset(REQUIRED_COLUMNS | OPTIONAL_COLUMNS)):
            raise ValueError("Use user_id, topic and feedback columns. feedback_id and team are optional.")
        for values in reader:
            if not values or (len(values) == 1 and not values[0].strip()):
                continue
            line = reader.line_num
            if len(values) != len(headers):
                raise ValueError(f"Row ending at line {line} has the wrong number of columns.")
            if len(rows) == ROW_LIMIT:
                raise ValueError("Use a CSV with at most 300 feedback records.")
            data = {key: value.strip() for key, value in zip(headers, values)}
            identifier = data.get("feedback_id") or f"CSV-{len(rows) + 1:03}"
            if identifier in ids or not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", identifier):
                raise ValueError(f"Line {line}: feedback_id must be unique and use up to 40 letters, numbers, dashes or underscores.")
            topic = data["topic"].casefold()
            if not topic or len(topic) > 60 or topic == "all" or any(ord(c) < 32 for c in topic):
                raise ValueError(f"Line {line}: use a topic of 1–60 characters other than 'all'.")
            if not 1 <= len(data["user_id"]) <= 80 or not 1 <= len(data["feedback"]) <= 1200:
                raise ValueError(f"Line {line}: user_id requires 1–80 characters and feedback requires 1–1200.")
            if "\x00" in "".join(values) or len(data.get("team", "")) > 80:
                raise ValueError(f"Line {line}: invalid text or team exceeds 80 characters.")
            ids.add(identifier)
            rows.append(Ticket(identifier, data["user_id"], topic, data.get("team", ""), data["feedback"]))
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
