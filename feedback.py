from collections import Counter
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from functools import lru_cache
import io
import math
import re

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
    rating: float | None = None
    rating_score: float | None = None  # 0 is the worst rating on the scale, 1 the best.
    date: str = ""


TICKETS = tuple(
    Ticket(f"FB-{i:03}", f"U-{6 if i == 9 else i:03}", topic, team, message)
    for i, (topic, team, message) in enumerate(SAMPLES, 1)
)
TOPICS = tuple(dict.fromkeys(ticket.topic for ticket in TICKETS))
STOP = set("""a an and are about at by can did do does for from how i in is it me my on or our of the their they to
user users was were what when where which who why with say said tell show have has had be been being this that these those
there here we you your he she his her its as so if any all some more most much many get got give than then them us not no
cause causes caused happen happens happened please could would should will just people customer customers someone
dont cant wont didnt doesnt isnt wasnt arent werent couldnt wouldnt shouldnt havent hasnt im ive its
kya hai hain ka ki ke ko se me mein aur kaun kab kyu kyun kaise kis tha thi the ho hota hoti""".split())
ALIASES = {
    "onboarding": "setup", "onboard": "setup", "invitation": "invite", "paid": "payment", "pay": "payment",
    "paying": "payment", "retried": "retry", "retries": "retry", "shipping": "delivery", "shipment": "delivery",
    "shipped": "delivery", "deliver": "delivery", "delivered": "delivery", "delivering": "delivery",
    "expensive": "price", "pricing": "price", "cost": "price", "costly": "price", "cheap": "price", "overpriced": "price",
    "signin": "login", "logon": "login", "laggy": "slow", "sluggish": "slow", "lag": "slow", "performance": "slow",
    "crashes": "crash", "crashed": "crash", "crashing": "crash", "mobile": "phone", "smartphone": "phone",
    "staff": "service", "employee": "service", "waiter": "service", "agent": "support", "helpdesk": "support",
    "refunded": "refund", "money-back": "refund", "categorie": "category",
}


@lru_cache(maxsize=20_000)
def _stem(word: str) -> str:
    """Fold plurals and common endings so 'exports' finds 'exporting'."""
    if word in ALIASES:
        return ALIASES[word]
    for ending, replacement in (("ies", "y"), ("sses", "ss"), ("ing", ""), ("ed", ""), ("s", "")):
        if word.endswith(ending) and len(word) - len(ending) >= 3 and not word.endswith(("ss", "us", "is")):
            word = word[:-len(ending)] + replacement
            if ending in {"ing", "ed"} and len(word) > 3 and word[-1] == word[-2] and word[-1] not in "lsz":
                word = word[:-1]
            break
    if len(word) > 4 and word.endswith("e"):
        word = word[:-1]
    return ALIASES.get(word, word)


# Compare every synonym in its stemmed form.
ALIASES = {word: _stem.__wrapped__(target) if target not in ALIASES else target for word, target in ALIASES.items()}
_stem.cache_clear()


# Indic vowel signs are not \w, so they are listed to keep those words whole.
WORD = re.compile(r"(?:[^\W_]|[\u0900-\u0dff])+")


def raw_words(text: str) -> list[str]:
    """Lower-case words in any script, without stop words."""
    return [word for word in WORD.findall(text.casefold().replace("’", "'").replace("'s", "").replace("'", ""))
            if word not in STOP and (len(word) > 1 or word.isdigit())]


def tokens(text: str) -> list[str]:
    return [_stem(word) for word in raw_words(text)]


def stats(topic: str = "all", tickets: tuple[Ticket, ...] = TICKETS) -> dict:
    scope = [ticket for ticket in tickets if topic == "all" or ticket.topic == topic]
    topics = {}
    for ticket in scope:
        topics.setdefault(ticket.topic, []).append(ticket.user)
    return {
        "tickets": len(scope),
        "users": len({ticket.user for ticket in scope}),
        "users_generated": sum(ticket.user_generated for ticket in scope),
        "known_users": len({ticket.user for ticket in scope if not ticket.user_generated}),
        "user_count_is_estimate": any(ticket.user_generated for ticket in scope),
        "topics": [{"name": name, "tickets": len(users), "users": len(set(users))} for name, users in topics.items()],
    }


CSV_LIMIT = 2_000_000
ROW_LIMIT = 5_000
TEXT_LIMIT = 4_000
csv.field_size_limit(CSV_LIMIT)
REQUIRED_COLUMNS = {"feedback"}
OPTIONAL_COLUMNS = {"user_id", "topic", "feedback_id", "team", "rating", "date"}


COLUMN_ALIASES = {
    "user_id": ("user_id", "customer_id", "respondent_id", "contact_id", "account_id", "reviewer_id", "user", "username", "user_name", "customer", "customer_name", "respondent", "participant", "email", "email_address", "reviewer", "reviewer_name", "author", "name", "profile_name"),
    "topic": ("topic", "category", "theme", "subject", "label", "issue_type", "feedback_category", "product_area", "product", "product_name", "department_name", "aspect"),
    "feedback": ("feedback", "feedback_text", "comment", "comments", "customer_feedback", "customer_review", "review", "reviews", "review_text", "reviewtext", "review_body", "review_content", "response", "message", "description", "text", "ticket_text", "ticket_description", "suggestion", "suggestions", "content", "body", "verbatim", "opinion", "complaint", "tweet", "remarks"),
    "feedback_id": ("feedback_id", "record_id", "response_id", "ticket_id", "review_id", "id"),
    "team": ("team", "department", "business_unit", "group", "segment", "store", "branch", "location", "region"),
    "rating": ("rating", "ratings", "star_rating", "stars", "star", "score", "review_rating", "review_score", "csat", "satisfaction", "customer_satisfaction_rating", "nps", "overall", "overall_rating"),
    "date": ("date", "created_at", "created", "timestamp", "submitted_at", "review_date", "feedback_date", "response_date", "datetime", "time", "at", "review_time", "date_added", "date_of_purchase"),
}
# Dates that do not say when the feedback was given.
NOT_WHEN = {"birth", "due", "expiry", "expiration", "renewal"}
FEEDBACK_WORDS = set("feedback comment comments review reviews response message description text suggestion suggestions complaint experience opinion improve like dislike think tell remarks verbatim".split())


def normalized_header(value: str) -> str:
    # "reviewText" and "Review Text" are the same header.
    value = re.sub(r"(?<=[a-z])(?=[A-Z])", "_", value)
    return re.sub(r"[\W_]+", "_", value.casefold()).strip("_")


def _delimiter(content: str) -> str:
    """Pick the separator from the header row, ignoring any inside quotes."""
    header = next((line for line in content.splitlines() if line.strip()), "")
    unquoted = re.sub(r'"[^"]*"', "", header)
    best = max(",;\t|", key=unquoted.count)
    return best if unquoted.count(best) else ","


def _csv_rows(content: str) -> list[list[str]]:
    """Split the file into rows, tolerating quotes that are not escaped."""
    if len(content.encode("utf-8")) > CSV_LIMIT:
        raise ValueError("Use a CSV file of 2 MB or less.")
    if "\x00" in content:
        raise ValueError("This file is not plain text. Save it as CSV and upload it again.")
    content = content.removeprefix("\ufeff").lstrip("\r\n")
    delimiter = _delimiter(content)
    for strict in (True, False):
        reader = csv.reader(io.StringIO(content, newline=""), delimiter=delimiter, strict=strict)
        try:
            return list(reader)
        except csv.Error as error:
            # An unclosed quote would swallow the rest of the file, so it is always an error.
            if "unexpected end" in str(error) or not strict:
                raise ValueError(f"Invalid CSV quoting near line {reader.line_num}.") from error
    return []


def _clean_headers(row: list[str]) -> list[str]:
    """Return usable, unique names; blank and repeated headers are numbered."""
    raw = [" ".join(column.split())[:120] for column in row]
    if not any(raw):
        raise ValueError("The first row must contain column names.")
    if len(raw) > 200:
        raise ValueError("Use at most 200 columns.")
    headers, seen = [], set()
    for position, name in enumerate(raw, 1):
        name = name if normalized_header(name) else f"Column {position}"
        candidate, copy = name, 2
        while normalized_header(candidate) in seen:
            candidate, copy = f"{name} ({copy})", copy + 1
        seen.add(normalized_header(candidate))
        headers.append(candidate)
    return headers


def _text_score(values: list[str]) -> float:
    """How much a column looks like written comments: long, varied, wordy values."""
    filled = [value.strip() for value in values if value.strip()]
    if not filled:
        return 0
    wordy = [value for value in filled if len(re.findall(r"[^\W\d_]{2,}", value)) >= 2 and not re.match(r"https?://|\S+@\S+$", value)]
    words = sum(min(len(value.split()), 40) for value in wordy) / len(filled)
    return words * (len(set(filled)) / len(filled)) ** 0.5


def _resolve_mapping(headers: list[str], column_map: dict[str, str] | None, sample: list[list[str]] | None = None) -> dict[str, str]:
    by_normalized = {normalized_header(column): column for column in headers}
    if column_map is not None:
        if not isinstance(column_map, dict) or set(column_map) - set(COLUMN_ALIASES):
            raise ValueError("Map only feedback, user_id, topic, team, feedback_id, rating and date.")
        mapped = {}
        for key, value in column_map.items():
            if not isinstance(value, str) or normalized_header(value) not in by_normalized:
                raise ValueError(f"Mapped column for {key} does not exist.")
            mapped[key] = by_normalized[normalized_header(value)]
        if len(set(mapped.values())) != len(mapped):
            raise ValueError("Map each field to a different CSV column.")
        return mapped
    columns = {header: [row[i] for row in sample or [] if i < len(row)] for i, header in enumerate(headers)}
    text_scores = {header: _text_score(values) for header, values in columns.items()}
    mapped = {}

    def candidates(key):
        return [by_normalized[alias] for alias in COLUMN_ALIASES[key] if alias in by_normalized]

    # Feedback first: an exact name wins, then the wordiest column with a feedback-like name.
    named = candidates("feedback")
    if "feedback" in by_normalized:
        mapped["feedback"] = by_normalized["feedback"]
    elif len(named) == 1 and text_scores[named[0]] >= 1:
        mapped["feedback"] = named[0]
    else:
        hinted = [header for header in headers if FEEDBACK_WORDS & set(normalized_header(header).split("_")) or header in named]
        pool = [header for header in hinted if text_scores[header] > 0] or headers
        best = max(pool, key=lambda header: text_scores[header])
        if text_scores[best] >= (1 if hinted else 3):
            mapped["feedback"] = best
        elif named:
            mapped["feedback"] = named[0]
    for key in ("user_id", "topic", "feedback_id", "team", "rating", "date"):
        found = [header for header in candidates(key) if header not in mapped.values()]
        if key in by_normalized and by_normalized[key] in found:
            mapped[key] = by_normalized[key]
        elif len(found) == 1 or (found and key in {"rating", "date"}):
            mapped[key] = found[0]
    if "date" not in mapped:
        # "Order Date" or "Date of visit"; the values are checked below.
        dated = [header for header in headers if header not in mapped.values()
                 and "date" in (parts := normalized_header(header).split("_")) and not NOT_WHEN & set(parts)]
        if dated:
            mapped["date"] = dated[0]
    # A rating column must hold numbers; a topic column must actually group records.
    rating = [value for value in columns.get(mapped.get("rating"), []) if value.strip()]
    if rating and sum(_number(value) is not None for value in rating) < len(rating) * 0.6:
        del mapped["rating"]
    dates = [value for value in columns.get(mapped.get("date"), []) if value.strip()]
    if dates and sum(_date_parts(value) is not None for value in dates) < len(dates) * 0.6:
        del mapped["date"]
    topics = [value.strip().casefold() for value in columns.get(mapped.get("topic"), []) if value.strip()]
    if len(topics) >= 20 and len(set(topics)) > len(topics) * 0.5:
        del mapped["topic"]
    return mapped


def inspect_csv(content: str, column_map: dict[str, str] | None = None) -> dict:
    """Suggest a column mapping from header names and a sample of the rows."""
    headers, *rows = _csv_rows(content) or [[]]
    headers = _clean_headers(headers)
    sample = [row for row in rows if any(value.strip() for value in row)][:200]
    mapping = _resolve_mapping(headers, column_map, sample)
    missing = sorted(REQUIRED_COLUMNS - set(mapping))
    generated_users = "user_id" not in mapping
    generated_topics = "topic" not in mapping
    warnings = []
    if generated_users:
        warnings.append("No customer column found, so each row counts as one respondent.")
    if generated_topics:
        warnings.append("No topic column found. Themes are still detected from the feedback text.")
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
    clauses = re.split(r"[;\n]+|\s+and\s+|,\s*(?=(?:use |map |feedback|topic|user_id|team|feedback_id|rating|date))", instruction.strip(), flags=re.I)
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


MONTHS = {name: number for number, name in enumerate(
    "jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def _number(value: str) -> float | None:
    """Read '4', '4.5', '4/5', '4 stars' or '4,5'."""
    match = re.match(r"\s*(-?\d+(?:[.,]\d+)?)\s*(?:/\s*\d+|stars?|out of \d+|%)?\s*$", value, re.I)
    return float(match.group(1).replace(",", ".")) if match else None


def _date_parts(value: str) -> tuple[int, int, int, bool] | None:
    """Return (year, first, second, ordered); 'ordered' means month and day are certain."""
    text = value.strip()
    if match := re.match(r"(\d{4})[-/.](\d{1,2})(?:[-/.](\d{1,2}))?(?!\d)", text):
        return int(match[1]), int(match[2]), int(match[3] or 1), True
    if match := re.match(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)", text):
        year = int(match[3])
        return year + 2000 if year < 100 else year, int(match[1]), int(match[2]), False
    if match := re.search(r"(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]{3})[a-z]*\.?,?[\s-]+(\d{4})", text):
        month = MONTHS.get(match[2].casefold())
        return (int(match[3]), month, int(match[1]), True) if month else None
    if match := re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})", text):
        month = MONTHS.get(match[1].casefold())
        return (int(match[3]), month, int(match[2]), True) if month else None
    if re.fullmatch(r"1\d{9}(?:\d{3})?", text):
        moment = datetime.fromtimestamp(int(text[:10]), tz=timezone.utc)
        return moment.year, moment.month, moment.day, True
    return None


def _parse_dates(values: list[str]) -> tuple[list[str], str | None]:
    """Normalise to ISO dates; one day/month order is chosen for the whole column."""
    parts = [_date_parts(value) for value in values]
    loose = [part for part in parts if part and not part[3]]
    day_first = not any(part[2] > 12 for part in loose)
    note = None
    if loose and day_first and not any(part[1] > 12 for part in loose):
        note = "Dates such as 03/04/2026 were read as day/month/year."
    result = []
    for part in parts:
        iso = ""
        if part:
            year, first, second, ordered = part
            month, day = (first, second) if ordered or not day_first else (second, first)
            try:
                iso = datetime(year, month, day).date().isoformat()
            except ValueError:
                pass
        result.append(iso)
    return result, note


def _rating_scale(values: list[float], header: str) -> tuple[float, float] | None:
    if not values or min(values) < 0 or max(values) > 100:
        return None
    top = 10 if "nps" in normalized_header(header) else next(limit for limit in (5, 10, 100) if max(values) <= limit)
    bottom = 0 if min(values) < 1 or top == 100 else 1
    return bottom, top


def load_csv(content: str, column_map: dict[str, str] | None = None) -> tuple[tuple[Ticket, ...], list[str]]:
    """Read every usable row and return notes about anything skipped or changed."""
    headers, *rows = _csv_rows(content) or [[]]
    headers = _clean_headers(headers)
    raw = []
    empty = malformed = 0
    for values in rows:
        if not any(value.strip() for value in values):
            continue
        if any(value.strip() for value in values[len(headers):]):
            malformed += 1
            continue
        raw.append((values + [""] * len(headers))[:len(headers)])
    mapping = _resolve_mapping(headers, column_map, raw[:200])
    if "feedback" not in mapping:
        raise ValueError("Choose the column that contains the feedback text.")
    positions = {key: headers.index(column) for key, column in mapping.items()}
    kept = []
    for values in raw:
        if values[positions["feedback"]].strip():
            kept.append(values)
        else:
            empty += 1
    if not kept:
        if malformed:
            raise ValueError("Every row has more values than the header. Put quotes around feedback that contains the separator.")
        raise ValueError("The CSV must contain at least one row with feedback text.")
    notes = []
    if len(kept) > ROW_LIMIT:
        kept = kept[:ROW_LIMIT]
        notes.append(f"Only the first {ROW_LIMIT:,} rows with feedback were used.")
    if empty:
        notes.append(f"Skipped {empty:,} row(s) without feedback text.")
    if malformed:
        notes.append(f"Skipped {malformed:,} row(s) with more values than the header.")

    def column(key):
        return [values[positions[key]].strip() for values in kept] if key in positions else [""] * len(kept)

    ids = column("feedback_id")
    if "feedback_id" in positions and (len(set(ids)) != len(ids) or not all(re.fullmatch(r"[A-Za-z0-9_-]{1,40}", value) for value in ids)):
        notes.append(f"'{mapping['feedback_id']}' is not a unique short ID, so records were numbered instead.")
        ids = [""] * len(kept)
    ratings = [_number(value) if value else None for value in column("rating")]
    scale = _rating_scale([value for value in ratings if value is not None], mapping.get("rating", ""))
    if "rating" in positions and scale is None:
        notes.append(f"'{mapping['rating']}' has no usable ratings from 0 to 100, so it was ignored.")
        ratings = [None] * len(kept)
    elif scale:
        notes.append(f"Ratings were read as {scale[0]}–{scale[1]}, where higher is better.")
    dates, date_note = _parse_dates(column("date"))
    if date_note:
        notes.append(date_note)
    if "date" in positions and not all(dates):
        notes.append(f"{sum(not value for value in dates):,} row(s) have no readable date and are left out of the trend.")

    rows = []
    shortened = 0
    for i, (user, topic, team, text) in enumerate(zip(column("user_id"), column("topic"), column("team"), column("feedback"))):
        topic = " ".join(topic.split()).casefold()[:60] or "uncategorized"
        topic = "all (label)" if topic == "all" else topic
        shortened += len(text) > TEXT_LIMIT
        rating = ratings[i]
        score = None if rating is None else max(0.0, min(1.0, (rating - scale[0]) / (scale[1] - scale[0])))
        rows.append(Ticket(ids[i] or f"CSV-{i + 1:03}", user[:80] or f"row-{i + 1:03}", topic, team[:80],
                           text[:TEXT_LIMIT], not user, rating, score, dates[i]))
    if shortened:
        notes.append(f"Shortened {shortened:,} very long comment(s) to {TEXT_LIMIT:,} characters.")
    return tuple(rows), notes


def parse_csv(content: str, column_map: dict[str, str] | None = None) -> tuple[Ticket, ...]:
    return load_csv(content, column_map)[0]


def rank(question: str, tickets) -> list[tuple[Ticket, float]]:
    """BM25 relevance over every record, best first.

    A record must cover a meaningful part of the question, so one incidental
    word in an unrelated question does not count as a match.
    """
    query = set(tokens(question))
    if not query or not tickets:
        return []
    documents = [Counter(tokens(f"{ticket.topic} {ticket.team} {ticket.text}")) for ticket in tickets]
    average = sum(sum(document.values()) for document in documents) / len(documents) or 1
    idf = {}
    for word in query:
        containing = sum(word in document for document in documents)
        idf[word] = math.log(1 + (len(documents) - containing + 0.5) / (containing + 0.5))
    total = sum(idf.values()) or 1
    scored = []
    for ticket, document in zip(tickets, documents):
        hits = [word for word in query if word in document]
        if not hits or sum(idf[word] for word in hits) / total < 0.2:
            continue
        length = 0.25 + 0.75 * sum(document.values()) / average
        scored.append((ticket, sum(idf[word] * document[word] * 2.2 / (document[word] + 1.2 * length) for word in hits)))
    scored.sort(key=lambda item: -item[1])
    # Weak matches on one word of a longer question are noise next to a strong match.
    return [item for item in scored if item[1] >= scored[0][1] * 0.35]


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
