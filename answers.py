"""Key-free answers to everyday questions about a feedback dataset.

A question is read for its intent (complaints, praise, priorities, trend and so
on) and its subject ("delivery", "login"). The numbers are counted from the
records, and every point cites the records behind it. No model is involved.
"""
from collections import Counter, defaultdict
from datetime import date
import re

from analytics import analyze_dataset
from feedback import Ticket, _stem, rank, raw_words, tokens
from insights import compact_excerpt, describe_actions

ADVERSE = {"negative", "mixed"}
SOURCE_LIMIT = 8

# First match wins, so the narrower intents come first.
INTENTS = (
    ("trend", r"trends?|over time|month(?:ly)?|week(?:ly)?|chang(?:ed|ing) (?:over|since)|increas\w*|decreas\w*|getting (?:better|worse)|recently|latest|samay"),
    ("rating", r"ratings?|stars?|scores?|csat|nps"),
    ("segment", r"which (?:topic|team|category|department|product|area|store|branch|location|region)s?|by (?:topic|team|category|department|product|store|branch|location|region)|compare"),
    ("improve", r"improv\w*|fix(?:ed)?|priorit\w*|address(?:ed)?|recommendations?|recommend we|suggest(?:ions?|ed)?|next steps?|action(?: plan|s)?|focus|"
                r"what should (?:we|i)|kya kar\w*|sudhar\w*|behtar"),
    ("complaints", r"complain\w*|problems?|issues?|negatives?|dislik\w*|hate|hates|unhappy|dissatisf\w*|frustrat\w*|pain ?points?|bad|worst|wrong|block(?:s|ers?|ing)?|"
                   r"concerns?|naraz\w*|gussa|dukhi|criticism|weakness\w*|fail\w*|struggl\w*|shikayat\w*|dikkat\w*|pareshani|samasya|kharab\w*|bekar|kami(?:yan)?"),
    ("praise", r"prais\w*|positives?|lik(?:e|es|ed)|lov(?:e|es|ed)|enjoy\w*|happy|satisf\w*|good|best|strengths?|compliments?|appreciat\w*|works? well|khush|accha|acha|achha|pasand"),
    ("sentiment", r"sentiments?|feel(?:ings?)?|opinions?|mood|overall|neutral|mixed"),
    ("themes", r"themes?|topics?|categor(?:y|ies)|common(?:ly)?|frequent(?:ly)?|mention(?:ed|s)? most|talk(?:ing)? about|subjects?|keywords?"),
    ("summary", r"summar\w*|overview|insights?|report|key (?:points|findings|takeaways)|analy[sz]\w*|main points?|conclusion|batao|bata do|saransh"),
    ("count", r"how many|how much|number of|count|percent\w*|share of|total|kitn[aei]"),
)
# "What do customers say?" asks about everybody, so it gets the summary.
EVERYONE = re.compile(r"\b(?:customers?|users?|people|clients?|feedback|reviews?|responses?|comments?|dataset|data|csv|file|log)\b", re.I)
# Questions about the file itself: "kitne rows h", "total customers", "which columns".
QUANTITY = r"how (?:many|much|big|large)|number of|no\.? of|count|total|size|k?h?itn[aeiy]+|ktne|kitney"
FACTS = (
    ("columns", r"columns?|fields?|headers?|cols?"),
    ("dates", r"date range|dates?|time ?(?:period|range|frame)|since when|from when|kab se|kab tak|period"),
    ("rows", r"rows?|records?|entries|entry|lines?|reviews?|feedbacks?|comments?|responses?|tickets?|data(?:set)?|csv|file"),
    ("customers", r"customers?|users?|people|persons?|respondents?|clients?|log|logo|reviewers?"),
    ("topics", r"topics?|categor(?:y|ies)|teams?"),
)
FACT_WORDS = re.compile(rf"\b(?:{QUANTITY}|{'|'.join(pattern for _, pattern in FACTS)}|names?|naam|list|uploaded?|present|available|contain\w*|cover\w*|"
                        r"different|distinct|unique|which|start\w*|end\w*)\b", re.I)
GREETING = re.compile(r"\W*(?:hi+|hello|hey|namaste|hii+|helo|test|ok|thanks?|help)\b[\s\w]{0,12}\W*", re.I)
COMPILED = [(name, re.compile(rf"\b(?:{pattern})\b", re.I)) for name, pattern in INTENTS]

# Words that ask for something without naming a subject.
GENERIC = {_stem(word) for word in """say saying said tell telling feedback review comment record response survey data dataset csv file row main major top biggest big
key common most often overall general give list find describe explain want need know see think thing thinking currently first next
let lets please using used user product app application company business service team area part side kind type customers clients
people mention mentioned face facing faced experience sabse zyada jyada log logo bare baare average total time every
reported report raise raised appear appears regarding related during across within also really biggest highest lowest
bola bole boli bolte bolna kaha kehte kehna likha batate batao kaisa kaise kaisi vs versus""".split()}
KEEP_IF_ALONE = {_stem(word) for word in ("service", "app", "product", "time", "team")}


def _ids(tickets, limit=3):
    return [ticket.id for ticket in tickets[:limit]]


def _plural(count: int, noun: str = "record") -> str:
    return f"{count:,} {noun}{'' if count == 1 else 's'}"


def _share(part: int, whole: int) -> int:
    return round(100 * part / whole) if whole else 0


def detect_intents(question: str) -> list[str]:
    return [name for name, pattern in COMPILED if pattern.search(question)]


def subject_words(question: str) -> list[str]:
    """Words naming what the question is about, after removing the intent words."""
    remaining = question
    for _, pattern in COMPILED:
        remaining = pattern.sub(" ", remaining)
    return list(dict.fromkeys(word for word in raw_words(remaining)
                              # "logon" is Hindi for people here, but it also stems to "login".
                              if word != "logon" and _stem(word) not in GENERIC and not word.isdigit()))


def _unknown_words(words: list[str], tickets) -> list[str]:
    vocabulary = {_stem(word) for ticket in tickets for word in raw_words(f"{ticket.topic} {ticket.team} {ticket.text}")}
    return [word for word in words if _stem(word) not in vocabulary]


def suggested_questions(analysis: dict) -> list[str]:
    """Starter questions that this dataset can answer."""
    questions = ["What are the main complaints?", "What should we improve first?", "What do customers like?"]
    named = [theme["name"] for theme in analysis["priorities"]
             if theme["name"] != "Other feedback" and theme["negative"] + theme["mixed"]]
    if named:
        questions.insert(1, f"What are people saying about {named[0].split(' / ')[0].split(' & ')[0].lower()}?")
    if analysis["trend"]:
        questions.append("Is feedback getting better or worse over time?")
    if analysis["rating"]:
        questions.append("What is the average rating?")
    if len(analysis["per_topic"]) > 1:
        questions.append("Which topic has the most negative feedback?")
    return questions[:6]


def _fact_asked(question: str) -> str | None:
    """Which property of the file is asked about, if the question names nothing else."""
    if subject_words(FACT_WORDS.sub(" ", question)) or set(detect_intents(FACT_WORDS.sub(" ", question))):
        return None
    counted = re.search(rf"\b(?:{QUANTITY})\b", question, re.I)
    for name, pattern in FACTS:
        if re.search(rf"\b(?:{pattern})\b", question, re.I) and (counted or name in ("columns", "dates")):
            return name
    return None


def _describe_file(fact: str, tickets, analysis, headers) -> dict:
    total = len(tickets)
    rows = f"{total:,} row{'' if total == 1 else 's'} of feedback"
    known = {ticket.user for ticket in tickets if not ticket.user_generated}
    customers = (f"{len(known):,} different customer{'' if len(known) == 1 else 's'}" if known
                 else "No customer column was found, so customers cannot be counted")
    days = sorted(ticket.date for ticket in tickets if ticket.date)
    dates = f"The dates run from {days[0]} to {days[-1]}" if days else "No date column was found"
    topics = [topic for topic in analysis["per_topic"] if topic["name"] != "uncategorized"]
    named = ", ".join(f"{topic['name']} ({topic['count']:,})" for topic in topics[:8]) + (" and more" if len(topics) > 8 else "")
    topic_text = f"{len(topics):,} topic{'' if len(topics) == 1 else 's'}: {named}" if topics else "No topic column was found"
    column_text = f"{len(headers):,} column{'' if len(headers) == 1 else 's'}: {', '.join(headers[:20])}" + (" and more" if len(headers) > 20 else "") if headers else None
    texts = {"rows": f"There {'is' if total == 1 else 'are'} {rows}", "customers": customers, "topics": topic_text, "dates": dates,
             "columns": column_text or "The sample data has no uploaded columns"}
    others = [text for name, text in texts.items() if name != fact and not (name == "columns" and not headers)]
    return {"intent": "facts", "headline": texts[fact] + ".", "points": [{"text": text + ".", "citations": []} for text in others],
            "sources": [], "note": None}


class _Pool:
    """The records a question covers, with their labels and themes."""

    def __init__(self, tickets: list[Ticket], records: dict[str, dict], order: list[Ticket] | None = None):
        self.tickets = order or tickets
        self.records = records
        self.total = len(self.tickets)
        self.counts = Counter(records[ticket.id]["sentiment"] for ticket in self.tickets)

    def having(self, sentiments) -> list[Ticket]:
        return [ticket for ticket in self.tickets if self.records[ticket.id]["sentiment"] in sentiments]

    def by_theme(self, tickets) -> list[tuple[str, list[Ticket]]]:
        groups = defaultdict(list)
        for ticket in tickets:
            groups[self.records[ticket.id]["theme"]].append(ticket)
        # The leftover group says little, so it goes last.
        return sorted(groups.items(), key=lambda item: (item[0] == "Other feedback", -len(item[1]), item[0]))


def _balance(pool: _Pool) -> str:
    parts = [f"{pool.counts[label]:,} {label}" for label in ("positive", "negative", "mixed", "neutral") if pool.counts[label]]
    return " and ".join([", ".join(parts[:-1]), parts[-1]]) if len(parts) > 1 else parts[0]


def _quote_points(tickets, limit=3):
    distinct = {ticket.text.casefold(): ticket for ticket in reversed(tickets)}
    return [{"text": f"“{compact_excerpt(ticket.text)}”", "citations": [ticket.id]} for ticket in list(distinct.values())[::-1][:limit]]


def _group_points(pool, tickets, noun, limit=4):
    points = []
    for name, members in pool.by_theme(tickets)[:limit]:
        points.append({"text": f"{name}: {_plural(len(members))} ({_share(len(members), len(tickets))}% of {noun}). "
                               f"For example: “{compact_excerpt(members[0].text, 140)}”", "citations": _ids(members)})
    return points


def _complaints(pool, about, analysis):
    found = pool.having(ADVERSE)
    if not found:
        return f"None of the {_plural(pool.total)}{about} reads as negative.", [], pool.tickets
    groups = pool.by_theme(found)
    headline = (f"{len(found):,} of {_plural(pool.total)}{about} ({_share(len(found), pool.total)}%) "
                f"{'is' if len(found) == 1 else 'are'} negative or mixed.")
    if len(groups) > 1 and groups[0][0] != "Other feedback" and len(groups[0][1]) > len(groups[1][1]):
        headline += f" The most common area is {groups[0][0].lower()}, with {len(groups[0][1]):,}."
    return headline, _group_points(pool, found, "these complaints"), found


def _praise(pool, about, analysis):
    found = pool.having({"positive"}) or pool.having({"mixed"})
    if not found:
        return f"None of the {_plural(pool.total)}{about} reads as positive.", [], pool.tickets
    return (f"{len(found):,} of {_plural(pool.total)}{about} ({_share(len(found), pool.total)}%) "
            f"{'is' if len(found) == 1 else 'are'} {'positive' if pool.counts['positive'] else 'partly positive'}."), \
        _group_points(pool, found, "this praise"), found


def _improve(pool, about, analysis):
    details = {theme["name"]: theme for theme in analysis["themes"]}
    found = pool.having(ADVERSE)
    if not found:
        return f"Nothing stands out to fix: none of the {_plural(pool.total)}{about} is negative.", [], pool.tickets
    groups = sorted(pool.by_theme(found), key=lambda item: (item[0] == "Other feedback", -details[item[0]]["priority_score"], -len(item[1])))
    points = [{"text": f"{position}. {name}: {_plural(len(members))} negative or mixed. {details[name]['action']}", "citations": _ids(members)}
              for position, (name, members) in enumerate(groups[:3], 1)]
    return f"Start with {groups[0][0].lower()}: it has {len(groups[0][1]):,} of the {len(found):,} negative or mixed records{about}.", points, \
        [ticket for _, members in groups[:3] for ticket in members[:4]]


def _trend(pool, about, analysis):
    trend = analysis["trend"]
    if not trend:
        return "There is no usable date column across more than one period, so a trend cannot be calculated.", [], pool.tickets
    periods = trend["periods"]
    middle = len(periods) // 2
    halves = []
    for group in (periods[:middle], periods[-middle:]):
        total = sum(period["count"] for period in group)
        halves.append((total, _share(sum(period["negative"] + period["mixed"] for period in group), total)))
    change = halves[1][1] - halves[0][1]
    direction = "getting worse" if change >= 5 else "getting better" if change <= -5 else "about the same"
    worst = max(periods, key=lambda period: ((period["negative"] + period["mixed"]) / period["count"], period["count"]))
    headline = (f"Feedback is {direction}: {halves[1][1]}% of the later half is negative or mixed, "
                f"compared with {halves[0][1]}% of the earlier half.")
    if trend["dated"] < 20:
        headline += f" Only {_plural(trend['dated'])} have dates, so treat this as a hint."
    in_worst = [ticket for ticket in pool.having(ADVERSE)
                if ticket.date and (ticket.date.startswith(worst["period"]) or trend["unit"] == "week" and _same_week(ticket.date, worst["period"]))]
    points = [{"text": f"The most negative {trend['unit']} is {worst['period']}: {worst['negative'] + worst['mixed']:,} of {_plural(worst['count'])}.",
               "citations": _ids(in_worst)}]
    return headline, points, in_worst or pool.having(ADVERSE)


def _same_week(day: str, start: str) -> bool:
    return 0 <= (date.fromisoformat(day) - date.fromisoformat(start)).days < 7


def _rating(pool, about, analysis, question=""):
    rated = [ticket for ticket in pool.tickets if ticket.rating is not None]
    wanted = re.search(r"\b(\d+(?:\.\d+)?)[\s-]*(?:stars?|ratings?|rated)\b|\b(?:stars?|ratings?|rated)\s*(?:of|=|is)?\s*(\d+(?:\.\d+)?)\b", question, re.I)
    if rated and wanted:
        value = float(wanted[1] or wanted[2])
        found = [ticket for ticket in rated if ticket.rating == value]
        return f"{len(found):,} of {_plural(len(rated), 'rated record')}{about} ({_share(len(found), len(rated))}%) gave a rating of {value:g}.", \
            _quote_points(found), found
    if not rated:
        headline, points, found = _sentiment(pool, about, analysis)
        return "This dataset has no rating column. " + headline, points, found
    average = sum(ticket.rating for ticket in rated) / len(rated)
    headline = f"The average rating is {average:.2f} across {_plural(len(rated), 'rated record')}{about}."
    counts = Counter(ticket.rating for ticket in rated)
    points = []
    if len(counts) <= 11:
        spread = ", ".join(f"{value:g}: {_share(counts[value], len(rated))}%" for value in sorted(counts, reverse=True))
        points.append({"text": f"Share of each rating: {spread}.", "citations": []})
    lowest = sorted(rated, key=lambda ticket: ticket.rating)
    themes = [(sum(t.rating for t in members) / len(members), name, members)
              for name, members in pool.by_theme(rated) if len(members) >= max(2, len(rated) * 0.03) and name != "Other feedback"]
    if len(themes) > 1:
        score, name, members = min(themes, key=lambda item: item[:2])
        points.append({"text": f"The lowest rated theme is {name.lower()}, at {score:.2f} over {_plural(len(members))}.",
                       "citations": _ids(sorted(members, key=lambda ticket: ticket.rating))})
    return headline, points, lowest


def _segment(pool, about, analysis, question=""):
    field = "team" if re.search(r"\b(?:team|department|store|branch|location|region)s?\b", question, re.I) else "topic"
    groups = defaultdict(list)
    for ticket in pool.tickets:
        value = getattr(ticket, field)
        if value and value != "uncategorized":
            groups[value].append(ticket)
    if len(groups) < 2:
        headline, points, found = _themes(pool, about, analysis)
        return f"This dataset does not have more than one {field} to compare. " + headline, points, found
    praise = re.search(r"\b(?:best|positive|happiest|highest|good|liked?)\b", question, re.I)
    wanted = {"positive"} if praise else ADVERSE
    word = "positive" if praise else "negative or mixed"
    rows = []
    for name, members in groups.items():
        hits = [ticket for ticket in members if pool.records[ticket.id]["sentiment"] in wanted]
        rows.append((len(hits), len(hits) / len(members), name, members, hits))
    rows.sort(key=lambda row: (-row[0], -row[1], row[2]))
    hits, _, name, members, found = rows[0]
    points = [{"text": f"{row[2]}: {row[0]:,} of {_plural(len(row[3]))} {word} ({_share(row[0], len(row[3]))}%).", "citations": _ids(row[4])}
              for row in rows[:5]]
    tied = [row[2] for row in rows if row[:2] == rows[0][:2]]
    if len(tied) > 1:
        return f"{len(tied)} {field}s tie for the most {word} feedback, with {_plural(hits)} each.", points, found or members
    return f"“{name}” has the most {word} feedback: {hits:,} of its {_plural(len(members))}.", points, found or members


def _themes(pool, about, analysis):
    groups = pool.by_theme(pool.tickets)
    points = []
    for name, members in groups[:5]:
        adverse = sum(pool.records[ticket.id]["sentiment"] in ADVERSE for ticket in members)
        points.append({"text": f"{name}: {_plural(len(members))}, of which {adverse:,} negative or mixed.", "citations": _ids(members)})
    return f"People mostly write about {groups[0][0].lower()} ({_plural(len(groups[0][1]))} of {pool.total:,}{about}).", points, \
        [ticket for _, members in groups for ticket in members[:2]]


def _sentiment(pool, about, analysis):
    points = []
    for label in ("negative", "positive", "mixed"):
        found = pool.having({label})
        if found:
            points.append({"text": f"{label.capitalize()} example: “{compact_excerpt(found[0].text, 140)}”", "citations": _ids(found, 1)})
    return f"Of {_plural(pool.total)}{about}: {_balance(pool)}.", points, pool.tickets


def _summary(pool, about, analysis):
    points = []
    adverse, positive = pool.having(ADVERSE), pool.having({"positive"})
    if adverse:
        name, members = pool.by_theme(adverse)[0]
        points.append({"text": f"Biggest concern: {name.lower()} ({_plural(len(members))}). “{compact_excerpt(members[0].text, 140)}”", "citations": _ids(members)})
        theme = next(theme for theme in analysis["themes"] if theme["name"] == name)
        points.append({"text": f"Next step: {theme['action']}", "citations": _ids(members)})
    if positive:
        name, members = pool.by_theme(positive)[0]
        points.append({"text": f"Working well: {name.lower()} ({_plural(len(members))}). “{compact_excerpt(members[0].text, 140)}”", "citations": _ids(members)})
    rating = analysis["rating"]
    extra = f" The average rating is {rating['average']:.2f}." if rating and not about else ""
    return f"{_plural(pool.total)}{about}: {_balance(pool)}.{extra}", points, adverse[:5] + positive[:3]


def _search(pool, about, analysis):
    return f"{_plural(pool.total)} mention{'s' if pool.total == 1 else ''} this: {_balance(pool)}.", _quote_points(pool.tickets), pool.tickets


def _versus(question: str, tickets, records) -> dict | None:
    """Compare two named subjects: "delivery vs payments", "compare delivery and payments"."""
    sides = re.split(r"\b(?:vs|versus)\b", question, flags=re.I)
    if len(sides) != 2 and (asked := re.search(r"\bcompare\s+(.+?)\s+(?:and|with|to|against|aur)\s+(.+)", question, re.I)):
        sides = [asked[1], asked[2]]
    if len(sides) != 2:
        return None
    topics = defaultdict(list)
    for ticket in tickets:
        topics[ticket.topic].append(ticket)
    compared = []
    for side in sides:
        stems = set(tokens(side))
        name = next((topic for topic in topics if topic != "uncategorized" and set(tokens(topic)) and set(tokens(topic)) <= stems), None)
        words = subject_words(side) or [word for word in raw_words(side) if _stem(word) in KEEP_IF_ALONE]
        members = topics[name] if name else [ticket for ticket in tickets if words and
                                             {_stem(word) for word in words} <= set(tokens(f"{ticket.topic} {ticket.team} {ticket.text}"))]
        if not members:
            return None
        hits = [ticket for ticket in members if records[ticket.id]["sentiment"] in ADVERSE]
        compared.append((_share(len(hits), len(members)), name or " ".join(words), members, hits))
    if compared[0][1] == compared[1][1]:
        return None
    worse, better = sorted(compared, key=lambda row: -row[0])
    if worse[0] == better[0]:
        headline = f"“{worse[1]}” and “{better[1]}” have the same share of negative or mixed feedback: {worse[0]}%."
    else:
        headline = f"“{worse[1]}” has more negative or mixed feedback: {worse[0]}% of its records, against {better[0]}% for “{better[1]}”."
    points = [{"text": f"{name}: {len(hits):,} of {_plural(len(members))} negative or mixed ({share}%).", "citations": _ids(hits or members)}
              for share, name, members, hits in compared]
    return {"intent": "segment", "headline": headline, "points": points, "note": None,
            "sources": list({ticket.id: ticket for _, _, members, hits in compared for ticket in (hits or members)[:4]}.values())}


HANDLERS = {"complaints": _complaints, "praise": _praise, "improve": _improve, "trend": _trend, "rating": _rating,
            "segment": _segment, "themes": _themes, "sentiment": _sentiment, "summary": _summary, "search": _search}


def _choose(intents: list[str], has_subject: bool) -> str | None:
    intents = [name for name in intents if name != "count"] or (["sentiment"] if intents else [])
    # "Which topic has the most complaints?" compares topics; "are complaints increasing?" is a trend.
    if intents and intents[0] == "rating" and "improve" in intents:
        return "improve"
    return intents[0] if intents else "search" if has_subject else None


def summarize(tickets: list[Ticket], analysis: dict) -> dict:
    """The report shown for a whole dataset."""
    return answer_question("summary", tickets, analysis)


def answer_question(question: str, tickets: list[Ticket], analysis: dict, earlier: list[str] | None = None,
                    source_limit: int = SOURCE_LIMIT, headers: list[str] | None = None) -> dict:
    """Answer from the records in scope, or return intent 'no_match'."""
    fact = _fact_asked(question)
    if fact:
        return _describe_file(fact, tickets, analysis, headers)
    if GREETING.fullmatch(question):
        return {"intent": "no_match", "headline": "Hello! Ask a question about this feedback.", "points": [], "sources": [], "note": None}
    records = {row["id"]: row for row in analysis["records"]}
    versus = _versus(question, tickets, records)
    if versus:
        return versus
    intents = detect_intents(question)
    words = subject_words(question)
    if not words and not intents:
        # "How is the service?" names only a general word; use it as the subject.
        words = [word for word in raw_words(question) if _stem(word) in KEEP_IF_ALONE]
    if not words and earlier:
        # A follow-up such as "what should be fixed?" keeps the previous subject.
        words = subject_words(earlier[-1])
    note = None
    ranked = []
    if words:
        ranked = rank(" ".join(words), tickets)
        if not ranked and earlier and not intents:
            ranked = rank(" ".join(words + subject_words(earlier[-1])), tickets)
    if words and not ranked:
        missing = _unknown_words(words, tickets) or words
        listed = ", ".join(f"“{word}”" for word in missing[:3])
        if not set(intents) - {"count"}:
            return {"intent": "no_match", "headline": f"No feedback mentions {listed}.", "points": [], "sources": [], "note": None}
        note = f"No feedback mentions {listed}, so this answer covers every record in scope."
        words = []
    elif words and (missing := _unknown_words(words, tickets)):
        listed = ", ".join(f"“{word}”" for word in missing[:3])
        note = f"No feedback mentions {listed}. These are the closest matches."
        words = [word for word in words if word not in missing] or words
    intent = _choose(intents, bool(words))
    if intent is None and EVERYONE.search(question):
        intent = "summary"
    if intent is None:
        return {"intent": "no_match", "headline": "This question does not name anything to look for in the feedback.",
                "points": [], "sources": [], "note": None}
    matched = [ticket for ticket, _ in ranked]
    if intent == "trend" and words:
        analysis = analyze_dataset(tuple(matched))
    # An order by relevance keeps the best examples first.
    pool = _Pool(tickets, records, matched if words else list(tickets))
    about = f" about {' '.join(words[:4])}" if words else ""
    handler = HANDLERS[intent]
    headline, points, found = handler(pool, about, analysis, question) if intent in ("segment", "rating") else handler(pool, about, analysis)
    cited = [ref for point in points for ref in point["citations"]]
    order = dict.fromkeys(cited + [ticket.id for ticket in found])
    by_id = {ticket.id: ticket for ticket in tickets}
    return {"intent": intent, "headline": headline, "points": points, "note": note,
            "sources": [by_id[ref] for ref in order][:max(source_limit, len(set(cited)))]}


def plan_actions(analysis: dict, sources: list[dict]) -> list[dict]:
    """Suggested actions for the highest-priority themes among the cited records."""
    shown = {row["id"]: row for row in sources}
    records = {row["id"]: row for row in analysis["records"]}
    actions = []
    for theme in analysis["priorities"]:
        cited = [ref for ref in shown if records[ref]["theme"] == theme["name"] and records[ref]["sentiment"] in ADVERSE]
        if cited:
            actions.append({"title": theme["name"], "action": theme["action"], "measure": theme["measure"],
                            "owner": theme["owner"], "citations": cited[:5]})
    actions.sort(key=lambda item: -len(item["citations"]))
    return describe_actions(actions[:3], sources, "rules")
