"""Deterministic, local analytics over every record in scope.

Sentiment and prioritization are transparent heuristics, not a trained model or
statistically representative estimates. Each record has exactly one primary theme.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
import re

from feedback import Ticket, raw_words, _stem
from sentiment import SENTIMENTS, classify_sentiment

SEVERE = re.compile(r"\b(?:lost data|data loss|security breach|fraud|double charg\w*|duplicate charg\w*|unable to log in|locked out|crash\w*|outage|cannot access|blocked|abandoned|failed payment|payment failed|unusable|cannot pay)\b", re.I)


@dataclass(frozen=True)
class ThemeRule:
    name: str
    pattern: str
    action: str
    measure: str = "Track how often this is reported before and after the change."
    owner: str = "Product"


RULES = (
    ThemeRule("Import & export", r"\b(?:csv|exports?|imports?|spreadsheet|reference column|utc|file format)\b", "Reproduce file operations with known fixtures and compare fields, time zones and totals.",
              "Count missing fields and differences between expected and exported totals.", "Engineering"),
    ThemeRule("Performance & reliability", r"\b(?:slow\w*|latency|loading|load time|takes ages|lag\w*|bugs?|buggy|glitch\w*|hangs?|crash\w*|freez\w*|timeout\w*|downtime|outage|disconnect\w*)\b", "Measure response times and failure rates for the reported workflow; reproduce on representative devices.",
              "Compare load times and crash rate before and after the fix.", "Engineering"),
    ThemeRule("Payments & billing", r"\b(?:payments?|card|retries?|retry|receipt|charges?|billing|refund\w*|fees?|pricing|subscription|renewal)\b", "Trace the transaction or billing flow through completion and verify expected statuses and confirmations.",
              "Track failed payments, wrong final statuses and missing receipts.", "Engineering"),
    ThemeRule("Access & collaboration", r"\b(?:invites?|invitations?|approv\w*|viewer|roles?|reviewer|read-only|permissions?|access|colleague|sharing|team activity)\b", "Walk through the task with each role; verify access, ownership and collaboration status.",
              "Track task completion and requests for access help.", "Product"),
    ThemeRule("Setup & onboarding", r"\b(?:setup|onboard\w*|checklist|bank account|bank connection|verification|demo workspace|sign[ -]?up|registration|first time)\b", "Test the initial user journey and measure completion, error and abandonment points.",
              "Track setup completion rate and the step where people leave.", "Product"),
    ThemeRule("Reporting & insights", r"\b(?:report\w*|dashboard|analytics|totals?|metric\w*|date filter|overdue|chart\w*|invoices?)\b", "Compare displayed metrics against known records and verify filters and inclusion criteria.",
              "Count mismatches between shown and known totals.", "Analytics"),
    ThemeRule("Service & support", r"\b(?:support|service|servers?|manager|management|customer service|helpdesk|response time|help center|agent|communication|email response|staff|rude|friendly|waiter|waitress|nobody replied|no reply|no response|call cent(?:er|re))\b", "Review recent support journeys and measure resolution and response quality.",
              "Track first response time and share of cases solved in one contact.", "Support"),
    ThemeRule("Mobile experience", r"\b(?:mobile|phone|small screen|responsive|rotate|tablet|ios|android)\b", "Reproduce the reported task on narrow screens and compare completion across devices.",
              "Compare task completion on phones and desktops.", "Design"),
    ThemeRule("Usability & navigation", r"\b(?:navigation|ui|ux|usability|interface|layout|button|menu|hard to find|difficult to use|confusing|intuitive)\b", "Observe users completing the relevant task; measure errors, time and task completion.",
              "Record task completion, errors and time on task.", "Design"),
    ThemeRule("Feature requests", r"\b(?:feature request|please add|would like|wish|missing feature|request for|need a|need an|want a)\b", "Validate the demand with affected users and define the smallest useful improvement.",
              "Count distinct customers who ask for the same thing.", "Product"),
    ThemeRule("Login & security", r"\b(?:privacy|security|breach|fraud|two-factor|authentication|passwords?|log[ -]?in|logs? me out|logging me out|otp|data loss|encryption)\b", "Review the reported risk with the responsible team and test relevant safeguards.",
              "Track open reports and time to close them.", "Engineering"),
    ThemeRule("Delivery & shipping", r"\b(?:deliver\w*|shipping|shipped|shipment|courier|dispatch\w*|arriv\w*|packag\w*|parcel|tracking)\b",
              "Follow late or damaged orders from dispatch to doorstep and find the step that causes the delay.",
              "Track on-time delivery rate and damaged-parcel reports.", "Operations"),
    ThemeRule("Price & value", r"\b(?:price\w*|expensive|cheap\w*|costs?|costly|overpriced|value for money|worth|money|discount\w*|mehn?ga)\b",
              "Compare price and what is included with close alternatives, and check that fees are shown early.",
              "Track price complaints and conversion after the change.", "Product"),
    ThemeRule("Product quality", r"\b(?:quality|defect\w*|faulty|damaged|durab\w*|flimsy|sturdy|material|battery|stopped working|fell apart|size|fit|fits)\b",
              "Inspect returned or reported items and look for a shared batch, part or supplier.",
              "Track return rate and repeat defects.", "Operations"),
    ThemeRule("Food & drink", r"\b(?:food|meals?|dish\w*|taste\w*|tasty|delicious|menu|flavou?r\w*|drinks?|coffee|portion\w*|lunch|dinner|breakfast)\b",
              "Check the named dishes for temperature, taste and consistency at busy hours.",
              "Track food complaints per shift.", "Operations"),
    ThemeRule("Place & cleanliness", r"\b(?:clean\w*|dirty|rooms?|bathroom|smell\w*|noise|noisy|parking|seating|atmosphere|ambien[ct]e)\b",
              "Inspect the reported areas at different times of day.",
              "Track cleanliness and comfort complaints per week.", "Operations"),
)
COMPILED_RULES = [(rule, re.compile(rule.pattern, re.I)) for rule in RULES]
# Words too general, or too emotional, to name a theme.
EXTRA_STOP = {_stem(word) for word in set("""really very just also still like going want need use used using after before
first second new make made every only even though without because always sometimes never another thank thanks team product
app application thing things user feedback work worked works working well issue issues problem problems time feature features
good great bad best worst better nice excellent amazing awesome love loved hate hated terrible awful horrible poor perfect
happy disappointed disappointing recommend definitely ever back now day days week year two one lot little bit too way
again
but place service experience order ordered ordering don cant dont wont didnt doesnt isnt wasnt couldnt wouldnt youll who where when while
over under out off down through own same both each few other such until about above against between during why how all any nor
customer customers person everyone everything anything nothing something someone would could should may might must shall per yet else
quite pretty almost enough far long short big small end whole old early late next last sure fine okay right left able away around
minutes minute hour hours month months times several three four five ten type sort item items put let keep say said says
tell ask asked give gave given getting makes done being does had were been are stars star rating review company
got went came come take took see know think feel felt look looks looking find found try tried buy bought""".split())}
OTHER_THEME = "Other feedback"
MAX_DISCOVERED = 8


def _terms(ticket: Ticket) -> dict[str, str]:
    """Distinct meaningful stems in a record, with the word as written."""
    found = {}
    for word in raw_words(ticket.text):
        stem = _stem(word)
        if len(word) >= 3 and not word.isdigit() and stem not in EXTRA_STOP:
            found.setdefault(stem, word)
    return found


def _known_theme(text: str):
    # Multiple distinct matched concepts are stronger than repeated wording.
    scored = [(len({match.casefold() for match in pattern.findall(text)}), index, rule)
              for index, (rule, pattern) in enumerate(COMPILED_RULES)]
    score, _, rule = max(scored, key=lambda item: (item[0], -item[1]))
    return rule if score else None


def _discover_themes(tickets: list[Ticket]) -> list[tuple[str, list[Ticket]]]:
    """Name themes for records outside the known rules by their most shared words."""
    pending = {ticket.id: (ticket, _terms(ticket)) for ticket in tickets}
    minimum = max(2, round(len(tickets) * 0.01))
    results = []
    while pending and len(results) < MAX_DISCOVERED:
        counts = Counter(stem for _, terms in pending.values() for stem in terms)
        if not counts:
            break
        stem, count = min(counts.items(), key=lambda item: (-item[1], item[0]))
        if count < minimum:
            break
        members = [(ticket, terms) for ticket, terms in pending.values() if stem in terms]
        spellings = Counter(terms[stem] for _, terms in members)
        label = min(spellings, key=lambda word: (-spellings[word], word)).capitalize()
        # Add a second word when most of the group shares it.
        partners = Counter(other for _, terms in members for other in terms if other != stem)
        if partners:
            other, shared = min(partners.items(), key=lambda item: (-item[1], item[0]))
            if shared >= max(2, len(members) * 0.6):
                label += " / " + next(terms[other] for _, terms in members if other in terms).capitalize()
        results.append((label, [ticket for ticket, _ in members]))
        for ticket, _ in members:
            del pending[ticket.id]
    if pending:
        results.append((OTHER_THEME, [ticket for ticket, _ in pending.values()]))
    return results


def _sentiment_counts(tickets: list[Ticket], labels: dict[str, str]) -> dict:
    counts = Counter(labels[ticket.id] for ticket in tickets)
    return {name: counts[name] for name in SENTIMENTS}


def _weighted_adverse(tickets, labels) -> float:
    return sum({"negative": 1, "mixed": .5}.get(labels[ticket.id], 0) for ticket in tickets)


def _priority(tickets, labels, most_adverse: float) -> int:
    """0-100 directional score: complaint volume 50, adverse share 30, severity 20.

    Volume is relative to the theme with the most complaints, so a large problem
    outranks a rare one. It does not establish real-world urgency.
    """
    adverse = _weighted_adverse(tickets, labels)
    if not adverse:
        return 0
    severe = sum(bool(SEVERE.search(ticket.text)) for ticket in tickets if labels[ticket.id] in {"negative", "mixed"})
    return min(100, round(50 * min(1, adverse / (most_adverse or adverse)) + 30 * adverse / len(tickets) + 20 * severe / len(tickets)))


def _priority_label(score: int) -> str:
    return "high" if score >= 65 else "medium" if score >= 35 else "low"


def _rating_summary(tickets: list[Ticket]) -> dict | None:
    rated = [ticket for ticket in tickets if ticket.rating is not None]
    if not rated:
        return None
    counts = Counter(ticket.rating for ticket in rated)
    return {"average": round(sum(ticket.rating for ticket in rated) / len(rated), 2), "rated": len(rated),
            "average_score": round(sum(ticket.rating_score for ticket in rated) / len(rated), 3),
            "distribution": [{"rating": value, "count": counts[value]} for value in sorted(counts)] if len(counts) <= 11 else []}


def _trend(tickets: list[Ticket], labels: dict[str, str]) -> dict | None:
    """Group dated records by day, week or month, depending on the span."""
    dated = [(date.fromisoformat(ticket.date), ticket) for ticket in tickets if ticket.date]
    if not dated:
        return None
    first, last = min(day for day, _ in dated), max(day for day, _ in dated)
    span = (last - first).days
    unit = "day" if span <= 21 else "week" if span <= 120 else "month" if span <= 1500 else "year"

    def period(day):
        if unit == "day":
            return day.isoformat()
        if unit == "week":
            return date.fromordinal(day.toordinal() - day.weekday()).isoformat()
        return day.strftime("%Y-%m") if unit == "month" else str(day.year)

    grouped = defaultdict(list)
    for day, ticket in dated:
        grouped[period(day)].append(ticket)
    if len(grouped) < 2:
        return None
    periods = []
    for name in sorted(grouped):
        members = grouped[name]
        rated = [ticket.rating for ticket in members if ticket.rating is not None]
        periods.append({"period": name, "count": len(members), **_sentiment_counts(members, labels),
                        "average_rating": round(sum(rated) / len(rated), 2) if rated else None})
    return {"unit": unit, "dated": len(dated), "periods": periods}


def analyze_dataset(tickets: tuple[Ticket, ...], topic: str = "all") -> dict:
    """Return scope metrics and primary theme assignments for *every* scoped record."""
    scoped = [ticket for ticket in tickets if topic == "all" or ticket.topic == topic]
    labels = {ticket.id: classify_sentiment(ticket.text, ticket.rating_score) for ticket in scoped}
    grouped: dict[str, list[Ticket]] = defaultdict(list)
    actions = {}
    unknown = []
    scope_users = len({ticket.user for ticket in scoped})
    known_users = len({ticket.user for ticket in scoped if not ticket.user_generated})
    for ticket in scoped:
        rule = _known_theme(ticket.text)
        if rule is None:
            unknown.append(ticket)
        else:
            grouped[rule.name].append(ticket)
            actions[rule.name] = (rule.action, rule.measure, rule.owner)
    # Feedback outside the known rules is grouped by its own shared words.
    for name, members in _discover_themes(unknown):
        grouped[name].extend(members)
        actions.setdefault(name, ("Read these records together, confirm what they share and agree one fix to test.",
                                  "Track how often this is reported before and after the change.", "Product"))

    most_adverse = max((_weighted_adverse(members, labels) for name, members in grouped.items() if name != OTHER_THEME), default=0)
    themed = []
    lookup = {}
    for name, members in grouped.items():
        score = _priority(members, labels, most_adverse)
        priority = _priority_label(score)
        sorted_members = sorted(members, key=lambda ticket: (
            labels[ticket.id] not in {"negative", "mixed"},
            not bool(SEVERE.search(ticket.text)), ticket.id
        ))
        themed.append({"name": name, "count": len(members),
                       "users": len({ticket.user for ticket in members}),
                       **_sentiment_counts(members, labels), "priority_score": score, "priority": priority,
                       "citations": [ticket.id for ticket in sorted_members[:5]],
                       "action": actions[name][0], "measure": actions[name][1], "owner": actions[name][2]})
        for member in members:
            # A positive record is not an adverse-priority item merely because
            # another record shares its theme.
            row_score = score if labels[member.id] in {"negative", "mixed"} else 0
            lookup[member.id] = {"theme": name, "priority_score": row_score, "priority": _priority_label(row_score)}

    themed.sort(key=lambda item: (-item["count"], item["name"]))
    priorities = sorted(themed, key=lambda item: (item["name"] == OTHER_THEME, -item["priority_score"], -item["count"], item["name"]))
    terms = Counter(word for ticket in scoped for word in _terms(ticket).values())
    by_topic = defaultdict(list)
    for ticket in scoped:
        by_topic[ticket.topic].append(ticket)
    return {
        "total": len(scoped), "users": scope_users, "known_users": known_users,
        "user_count_is_estimate": any(ticket.user_generated for ticket in scoped),
        "sentiment": _sentiment_counts(scoped, labels),
        "rating": _rating_summary(scoped), "trend": _trend(scoped, labels),
        "themes": themed, "priorities": priorities,
        "top_terms": [{"term": word, "count": count} for word, count in sorted(terms.items(), key=lambda item: (-item[1], item[0]))[:15]],
        "per_topic": [{"name": name, "count": len(members),
                       "users": len({ticket.user for ticket in members}),
                       **_sentiment_counts(members, labels)}
                      for name, members in sorted(by_topic.items(), key=lambda item: (-len(item[1]), item[0]))],
        "records": [{"id": ticket.id, "topic": ticket.topic, "team": ticket.team, "text": ticket.text,
                     "rating": ticket.rating, "date": ticket.date, "sentiment": labels[ticket.id], **lookup[ticket.id]} for ticket in scoped],
        "coverage": {"analyzed": len(scoped), "total": len(scoped),
                     "method": "Local sentiment and theme rules; every record in scope."},
        "methodology": {
            "sentiment": "VADER English lexicon with product and Hinglish additions. Clear customer ratings settle vague text. Sarcasm may be missed.",
            "theme": "Each record receives one primary theme from keyword rules, or from the words it shares with other records.",
            "priority": "0–100 directional score: complaint volume relative to the largest theme (50%), adverse share (30%), severe complaint share (20%); mixed counts as half.",
            "users": "Generated per-row identifiers are not verified unique customers." if any(ticket.user_generated for ticket in scoped) else "Distinct supplied user identifiers in the selected scope.",
        },
    }
