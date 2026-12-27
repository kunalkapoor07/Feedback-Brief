from collections import Counter
from dataclasses import asdict, dataclass
import hashlib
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


def stats(topic: str = "all") -> dict:
    scope = [ticket for ticket in TICKETS if topic == "all" or ticket.topic == topic]
    return {
        "tickets": len(scope),
        "users": len({ticket.user for ticket in scope}),
        "topics": [
            {"name": name, "tickets": sum(ticket.topic == name for ticket in scope),
             "users": len({ticket.user for ticket in scope if ticket.topic == name})}
            for name in TOPICS if topic == "all" or name == topic
        ],
    }


STORE = InMemoryVectorStore(LocalEmbeddings())
STORE.add_documents([
    Document(id=ticket.id, page_content=f"{ticket.topic} {ticket.team} {ticket.text}", metadata=asdict(ticket))
    for ticket in TICKETS
])


def retrieve(question: str, topic: str) -> list[dict]:
    query = set(tokens(question))
    if not query:
        return []
    matches = STORE.similarity_search_with_score(
        question, k=len(TICKETS),
        filter=lambda doc: topic == "all" or doc.metadata["topic"] == topic,
    )
    return [
        doc.metadata for doc, score in matches
        if score >= 0.14 and query.intersection(tokens(doc.page_content))
    ][:4]
