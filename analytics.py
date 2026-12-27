"""Deterministic, local analytics over every record in scope.

Sentiment and prioritization are transparent heuristics, not a trained model or
statistically representative estimates. Each record has exactly one primary theme.
"""
from collections import Counter, defaultdict
from dataclasses import dataclass
import math
import re

from feedback import Ticket, tokens

SENTIMENTS = ("positive", "negative", "neutral", "mixed")
POSITIVE = set("excellent amazing great fantastic wonderful good love loved useful helpful helped easy easier smooth seamless perfect reliable fast faster quick quickly clear clearly intuitive satisfied happy appreciate appreciated responsive resolved fixed works worked successful success convenient impressed immediately recommend pleased".split())
NEGATIVE = set("bad poor awful terrible horrible hate hated frustrating frustrated frustration confusing confused unclear slow slower delayed delay broken fails failed failure failing error errors bug bugs crash crashes crashed crashing missing misaligned wrong incorrect inaccurate complicated difficult hard stuck blocked blocker blocking abandoned unusable unreliable duplicate duplicates overdue unexpected expensive unhappy disappointed disappointing frustrated useless impossible manual manually cumbersome tedious inconvenience painful lag laggy freezes frozen downtime issue issues problem problems".split())
NEGATIONS = {"not", "never", "no", "cannot", "can't", "couldn't", "didn't", "doesn't", "don't", "won't", "wasn't", "isn't", "weren't", "wouldn't", "shouldn't", "without"}
ADVERSE_PATTERNS = (
    r"\b(?:cannot|can['’]t|couldn['’]t|could not|unable to|impossible to)\b",
    r"\b(?:not|never|didn['’]t|doesn['’]t)\s+(?:tell|told|show|arriv\w*|explain|respond\w*|load\w*|open\w*|save\w*|send\w*|receive\w*|find\w*|let|complete\w*)\b",
    r"\bno\s+(?:date filter|filter|way|option|confirmation|response|support|receipt|notification|access)\b",
    r"\b(?:drops?|omits?|lost|abandoned|stayed pending|still pending|work around|workaround|shift by a day|expected only)\b",
)
SEVERE = re.compile(r"\b(?:lost data|data loss|security breach|fraud|double charg\w*|duplicate charg\w*|unable to log in|locked out|crash\w*|outage|cannot access|blocked|abandoned|failed payment|payment failed|unusable|cannot pay)\b", re.I)


@dataclass(frozen=True)
class ThemeRule:
    name: str
    pattern: str
    action: str


RULES = (
    ThemeRule("Import & export", r"\b(?:csv|exports?|imports?|spreadsheet|reference column|utc|file format)\b", "Reproduce file operations with known fixtures and compare fields, time zones and totals."),
    ThemeRule("Performance & reliability", r"\b(?:slow|latency|loading|load time|takes ages|lag\w*|crash\w*|freez\w*|timeout\w*|downtime|outage|disconnect\w*)\b", "Measure response times and failure rates for the reported workflow; reproduce on representative devices."),
    ThemeRule("Payments & billing", r"\b(?:payments?|card|retries?|retry|receipt|charges?|billing|refund\w*|fees?|pricing|subscription|renewal)\b", "Trace the transaction or billing flow through completion and verify expected statuses and confirmations."),
    ThemeRule("Access & collaboration", r"\b(?:invites?|invitations?|approv\w*|viewer|roles?|reviewer|read-only|permissions?|access|colleague|sharing|team activity)\b", "Walk through the task with each role; verify access, ownership and collaboration status."),
    ThemeRule("Setup & onboarding", r"\b(?:setup|onboard\w*|checklist|bank account|bank connection|verification|demo workspace|sign[ -]?up|registration|first time)\b", "Test the initial user journey and measure completion, error and abandonment points."),
    ThemeRule("Reporting & insights", r"\b(?:report\w*|dashboard|analytics|totals?|metric\w*|date filter|overdue|chart\w*|invoices?)\b", "Compare displayed metrics against known records and verify filters and inclusion criteria."),
    ThemeRule("Support & communication", r"\b(?:support|customer service|helpdesk|response time|help center|agent|communication|email response)\b", "Review recent support journeys and measure resolution and response quality."),
    ThemeRule("Mobile experience", r"\b(?:mobile|phone|small screen|responsive|rotate|tablet|ios|android)\b", "Reproduce the reported task on narrow screens and compare completion across devices."),
    ThemeRule("Usability & navigation", r"\b(?:navigation|ui|ux|usability|interface|layout|button|menu|hard to find|difficult to use|confusing|intuitive)\b", "Observe users completing the relevant task; measure errors, time and task completion."),
    ThemeRule("Feature requests", r"\b(?:feature request|please add|would like|wish|missing feature|request for|need a|need an|want a)\b", "Validate the demand with affected users and define the smallest useful improvement."),
    ThemeRule("Security & privacy", r"\b(?:privacy|security|breach|fraud|two-factor|authentication|password|data loss|encryption)\b", "Review the reported risk with the responsible team and test relevant safeguards."),
)
COMPILED_RULES = [(rule, re.compile(rule.pattern, re.I)) for rule in RULES]
EXTRA_STOP = set("really very just also still like got get going want need use used using could would should please after before first second new make made much many every only even though without because always sometimes never another. thank thanks team product app application thing things user customer feedback service work worked works well issue issues problem problems time feature features".split()) | POSITIVE | NEGATIVE


def classify_sentiment(text: str) -> str:
    """A negation-aware lexicon with an explicit mixed category.

    Unrecognized/sarcastic feedback can be classified incorrectly; callers show
    this as directional heuristic sentiment, never Claude sentiment.
    """
    words = re.findall(r"[a-z]+(?:'[a-z]+)?|[.!?;,:]", text.casefold().replace("’", "'"))
    positive = negative = 0
    for i, word in enumerate(words):
        if word not in POSITIVE and word not in NEGATIVE:
            continue
        negated = False
        for previous in words[max(i - 3, 0):i][::-1]:
            if previous in {".", "!", "?", ";", ",", ":", "but", "however", "although"}:
                break
            if previous in NEGATIONS:
                # "not only good" is an intensifier, not a negation.
                if previous == "not" and "only" in words[max(i - 2, 0):i]:
                    continue
                negated = not negated
        if (word in POSITIVE and not negated) or (word in NEGATIVE and negated):
            positive += 1
        else:
            negative += 1
    # Explicit inability, omitted content and failed workflows often lack a
    # conventional emotion word; avoid counting a phrase as a separate vote.
    if any(re.search(pattern, text, flags=re.I) for pattern in ADVERSE_PATTERNS):
        negative = max(negative, 1)
    if re.search(r"\b(?:work(?:s|ed)? for me|no complaints|without changes|without problems|without issues)\b", text, re.I):
        positive = max(positive, 1)
    if positive and negative:
        return "mixed"
    if positive:
        return "positive"
    if negative:
        return "negative"
    return "neutral"


def _terms(text: str) -> Counter:
    return Counter(word for word in tokens(text) if word.isalpha() and len(word) >= 3 and word not in EXTRA_STOP)


def _known_theme(text: str):
    # Multiple distinct matched concepts are stronger than repeated wording.
    scored = [(len({match.casefold() for match in pattern.findall(text)}), index, rule)
              for index, (rule, pattern) in enumerate(COMPILED_RULES)]
    score, _, rule = max(scored, key=lambda item: (item[0], -item[1]))
    return rule if score else None


def _cosine(left: dict, right: dict) -> float:
    dot = sum(value * right.get(word, 0) for word, value in left.items())
    lnorm = math.sqrt(sum(value * value for value in left.values()))
    rnorm = math.sqrt(sum(value * value for value in right.values()))
    return dot / (lnorm * rnorm) if lnorm and rnorm else 0


def _discover_clusters(tickets: list[Ticket]) -> list[tuple[str, str, list[Ticket]]]:
    """Greedy TF-IDF grouping for records outside the recognizable themes."""
    if not tickets:
        return []
    bags = [_terms(ticket.text) for ticket in tickets]
    frequency = Counter(word for bag in bags for word in bag)
    idf = {word: math.log((1 + len(tickets)) / (1 + count)) + 1 for word, count in frequency.items()}
    clusters = []
    for ticket, bag in zip(tickets, bags):
        vector = {word: (1 + math.log(count)) * idf[word] for word, count in bag.items()}
        best = None
        best_score = 0.24
        for cluster in clusters:
            similarity = _cosine(vector, cluster["vector"])
            if similarity > best_score:
                best, best_score = cluster, similarity
        if best is None:
            clusters.append({"tickets": [ticket], "terms": bag.copy(), "vector": vector.copy()})
        else:
            best["tickets"].append(ticket)
            best["terms"].update(bag)
            for word, weight in vector.items():
                best["vector"][word] = best["vector"].get(word, 0.0) + weight
    results = []
    for cluster in clusters:
        keywords = sorted(cluster["terms"], key=lambda word: (-cluster["terms"][word], word))[:2]
        if keywords:
            label = " / ".join(word.capitalize() for word in keywords)
        else:
            topic = cluster["tickets"][0].topic
            label = topic.capitalize() if topic != "uncategorized" else "Other feedback"
        results.append((label, "Review representative feedback, validate the shared need and define a measurable next step.", cluster["tickets"]))
    return results


def _sentiment_counts(tickets: list[Ticket], labels: dict[str, str]) -> dict:
    counts = Counter(labels[ticket.id] for ticket in tickets)
    return {name: counts[name] for name in SENTIMENTS}


def _priority(tickets, labels, total, scope_users: int) -> int:
    """0–100 directional score: adverse share 45, affected scope 30, severity 25.

    Mixed sentiment contributes half an adverse record. A report of a serious
    workflow disruption increases priority but does not establish real-world urgency.
    """
    if not tickets or not total:
        return 0
    adverse = [ticket for ticket in tickets if labels[ticket.id] in {"negative", "mixed"}]
    weighted = sum(1 if labels[ticket.id] == "negative" else .5 for ticket in adverse)
    affected_users = len({ticket.user for ticket in adverse})
    severe = sum(bool(SEVERE.search(ticket.text)) for ticket in adverse)
    score = (45 * weighted / len(tickets) + 30 * affected_users / max(scope_users, 1)
             + 25 * severe / len(tickets))
    return min(100, round(score))


def _priority_label(score: int) -> str:
    return "high" if score >= 65 else "medium" if score >= 35 else "low"


def analyze_dataset(tickets: tuple[Ticket, ...], topic: str = "all") -> dict:
    """Return scope metrics and primary theme assignments for *every* scoped record."""
    scoped = [ticket for ticket in tickets if topic == "all" or ticket.topic == topic]
    labels = {ticket.id: classify_sentiment(ticket.text) for ticket in scoped}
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
            actions[rule.name] = rule.action
    # Unexpected domain feedback is still clustered by shared weighted terms,
    # rather than forced into invoice-specific labels.
    for name, action, members in _discover_clusters(unknown):
        grouped[name].extend(members)
        actions[name] = action

    themed = []
    lookup = {}
    for name, members in grouped.items():
        score = _priority(members, labels, len(scoped), scope_users)
        priority = _priority_label(score)
        sorted_members = sorted(members, key=lambda ticket: (
            labels[ticket.id] not in {"negative", "mixed"},
            not bool(SEVERE.search(ticket.text)), ticket.id
        ))
        themed.append({"name": name, "count": len(members),
                       "users": len({ticket.user for ticket in members}),
                       **_sentiment_counts(members, labels), "priority_score": score, "priority": priority,
                       "citations": [ticket.id for ticket in sorted_members[:5]], "action": actions[name]})
        for member in members:
            # A positive record is not an adverse-priority item merely because
            # another record shares its theme.
            row_score = score if labels[member.id] in {"negative", "mixed"} else 0
            lookup[member.id] = {"theme": name, "priority_score": row_score, "priority": _priority_label(row_score)}

    themed.sort(key=lambda item: (-item["count"], item["name"]))
    priorities = sorted(themed, key=lambda item: (-item["priority_score"], -item["count"], item["name"]))
    terms = Counter(word for ticket in scoped for word in _terms(ticket.text))
    by_topic = defaultdict(list)
    for ticket in scoped:
        by_topic[ticket.topic].append(ticket)
    return {
        "total": len(scoped), "users": scope_users, "known_users": known_users,
        "user_count_is_estimate": any(ticket.user_generated for ticket in scoped),
        "sentiment": _sentiment_counts(scoped, labels),
        "themes": themed, "priorities": priorities,
        "top_terms": [{"term": word, "count": count} for word, count in sorted(terms.items(), key=lambda item: (-item[1], item[0]))[:15]],
        "per_topic": [{"name": name, "count": len(members),
                       "users": len({ticket.user for ticket in members}),
                       **_sentiment_counts(members, labels)}
                      for name, members in sorted(by_topic.items(), key=lambda item: (-len(item[1]), item[0]))],
        "records": [{"id": ticket.id, "topic": ticket.topic, "team": ticket.team, "text": ticket.text,
                     "sentiment": labels[ticket.id], **lookup[ticket.id]} for ticket in scoped],
        "coverage": {"analyzed": len(scoped), "total": len(scoped),
                     "method": "Local heuristic sentiment, primary keyword/TF-IDF themes; every record in scope."},
        "methodology": {
            "sentiment": "English lexicon with negation; mixed feedback is separately labeled. Sarcasm and domain language may be missed.",
            "theme": "Each record receives one primary theme via keyword rules or weighted-term similarity for unknown domains.",
            "priority": "0–100 directional score: adverse share (45%), affected share of scoped user identifiers (30%), severe complaint share (25%); mixed receives half adverse weight.",
            "users": "Generated per-row identifiers are not verified unique customers." if any(ticket.user_generated for ticket in scoped) else "Distinct supplied user identifiers in the selected scope.",
        },
    }
