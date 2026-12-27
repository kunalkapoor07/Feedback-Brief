"""Key-free sentiment labels: VADER plus product-feedback language and star ratings.

VADER (MIT licence) supplies a general English lexicon with negation and
intensity handling. The additions cover product complaints that carry no emotion
word ("never arrived", "still pending") and common Hinglish words.
"""
import re

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

SENTIMENTS = ("positive", "negative", "neutral", "mixed")

DOMAIN_WORDS = {
    # Product problems that VADER treats as neutral.
    **dict.fromkeys(("slow", "slower", "slowly", "sluggish", "laggy", "lag", "lags", "lagging", "glitchy", "glitch",
                     "glitches", "bug", "bugs", "buggy", "freezes", "freezing", "unresponsive", "downtime"), -2.0),
    **dict.fromkeys(("crash", "crashes", "crashed", "crashing", "broken", "broke", "breaks", "unusable", "defective",
                     "faulty", "useless", "worthless", "garbage", "junk", "rubbish"), -2.6),
    **dict.fromkeys(("late", "delayed", "delay", "delays", "missing", "incomplete", "incorrect", "inaccurate",
                     "misaligned", "duplicate", "overdue", "unclear", "complicated", "cumbersome", "tedious",
                     "manually", "overpriced", "expensive", "pricey", "costly", "dirty", "stale", "soggy", "bland",
                     "tasteless", "flimsy", "noisy", "outdated", "abandoned", "stuck", "damaged", "leaking",
                     "uncomfortable", "refund", "unhelpful", "unreliable", "inconvenient", "overcooked",
                     "undercooked", "mediocre", "underwhelming", "returned", "cramped", "lacking", "lacks"), -1.7),
    # Product praise.
    **dict.fromkeys(("fast", "faster", "quick", "quickly", "smooth", "smoothly", "seamless", "intuitive", "responsive",
                     "reliable", "simple", "simpler", "clear", "clearly", "affordable", "durable", "sturdy", "tasty", "fresh",
                     "comfortable", "convenient", "accurate", "resolved", "immediately", "instantly", "prompt",
                     "promptly", "flawless", "flawlessly", "delicious", "recommended", "attentive", "crisp"), 1.8),
    **dict.fromkeys(("works", "worked", "working"), 1.0),
    # Hinglish.
    **dict.fromkeys(("acha", "accha", "achha", "achi", "acchi", "badhiya", "badiya", "mast", "shandar", "zabardast",
                     "sahi", "pasand"), 2.2),
    **dict.fromkeys(("bekar", "bekaar", "kharab", "kharaab", "ghatiya", "bakwas", "bakwaas", "ganda", "dikkat",
                     "pareshan", "pareshaan", "mushkil", "mehnga", "mehenga", "dheere", "atak"), -2.2),
    # Everyday words whose general score misleads in feedback.
    **dict.fromkeys(("please", "feature", "share", "shared", "help", "support", "party", "number", "credit", "chance",
                     "alert", "certain", "important", "interest", "pay", "demand", "want", "wanted",
                     "cancel", "play", "playing", "top", "natural"), 0.0),
}

# Complaints stated as facts. Each match counts once, however many patterns hit.
ADVERSE = re.compile("|".join((
    r"\b(?:not|never|no longer|nor|don't think|do not think)\s+(?:\w+\s+){0,4}?(?:recommend\w*|be back|(?:come|comes|coming|go|going|step\w*|running) (?:back|again|there|here|foot|forward)|return\w*|"
    r"buy(?:ing)?|dine|dining|eat(?:ing)?|order(?:ing)?|purchas\w*|worth|up to par|edible|as good|that good|good enough|a fan|included|acceptable|like (?:his|her|my|the|this|it|that))\b",
    r"\bwon't (?:\w+ ){0,2}(?:be back|go back|return|buy|recommend|order)\b",
    r"\b(?:money back|return(?:ed|ing)? (?:it|this|the)|sen(?:d|t|ding) (?:it|this|them) back|down the drain|go else ?where|look elsewhere|never again|last time (?:i|we|buying|ordering)|steer clear|"
    r"let ?down|piece of (?:trash|junk|crap)|a joke|(?:zero|one|1|0) stars?|(?:2|two) thumbs down|leaves? a lot to be desired|fails? to|was hoping for|"
    r"low quality|poor(?:ly)?|uninspired|inedible|flaws?|do(?:n't| not) (?:go|buy|do it|bother|waste)|blew up|gets? (?:\w+ )?hot|"
    r"(?:lasts?|lasted) (?:only|just|one)|(?:lasts?|lasted) .{0,12}(?:hours|days|weeks)|had to (?:return|wait|pull|keep|call|ask|contact))\b",
    r"\b(?:cannot|can't|couldn't|could not|unable to|impossible to)\b(?! (?:be happier|be more pleased|recommend (?:\w+ )?(?:enough|more)|go wrong|say enough|live without|wait|ask for|beat))",
    r"\b(?:not|never|didn't|doesn't|does not|did not|don't|won't|will not|wouldn't)\s+(?:even\s+|really\s+|actually\s+)?"
    r"(?:tell|told|show|arriv\w*|explain\w*|respond\w*|repl(?:y|ied)|load\w*|open\w*|save\w*|send\w*|receive\w*|find\w*|let|complete\w*|"
    r"work\w*|fit\w*|hold\w*|last\w*|charge\w*|turn\w*|connect\w*|come back|coming back|be back|go back|going back|return\w*|buy\w*|bother|waste|update\w*|sync\w*|match\w*)\b",
    r"\bno\s+(?:date filter|filter|way|option|confirmation|response|reply|support|receipt|notification|access|help|answer|refund|flavou?r|sound|signal)\b",
    r"\bno(?:body|\s*one)\s+(?:\w+\s+)?(?:repl\w*|respond\w*|answer\w*|help\w*|car\w*|came|knew|explain\w*)\b",
    r"\b(?:drops?|omits?|stayed pending|still (?:pending|waiting|not|no)|work ?around|shift by a day|expected only|only said there was)\b",
    r"\b(?:waste of|stay away|avoid (?:this|at)|gave up|give up|fell apart|falls? apart|stopped working|quit working|died|"
    r"too (?:small|big|long|short|loud|slow|expensive|much|many|hard|salty|dry|cold|hot|complicated|low|heavy)|"
    r"waited|waiting|took (?:forever|ages|too long|over|more than)|(?:was|were|came|arrived|is) (?:\w+ )?(?:cold|dry|empty|wrong|late|old)|"
    r"wrong (?:\w+ )?(?:item|order|size|colou?r|product|amount|address)|charged (?:me )?twice|double charged|keeps? (?:logging|crashing|failing|asking|freezing|disconnecting)|"
    r"logs? me out|took \w+ (?:days|weeks|months)|hidden (?:fee|charge)s?|needs? (?:improvement|to improve|work)|could be (?:better|faster|cheaper))\b",
    r"\b(?:nahi|nahin|nhi)\s+(?:\w+\s+)?(?:hota|hoti|ho|hua|hui|chal\w*|mil\w*|aa\w*|kar\w*|kr|khul\w*|raha|rahi|rha|rhi)\b",
)))
SATISFIED = re.compile(
    r"\b(?:out of this world|above and beyond|to die for|thumbs up|(?:five|5) stars?|must (?:visit|have|try|buy)|(?:exactly|just) (?:what|as) (?:i|we|described|advertised|expected)\b|gets? the job done|on time|"
    r"reasonably priced|good price|great price|couldn't ask for more|couldn't be happier|could not be happier|high quality|quality product|flavou?rful|rocks|creamy|tender|hooked)\b|"
    r"\b(?:works?|worked) (?:for me|great|well|fine|perfectly|as (?:expected|described|advertised))\b|\bno (?:complaints|problems?|issues?|trouble)\b"
    r"|\bwithout (?:changes|(?:any )?(?:problems?|issues?|trouble))\b|\b(?:will|would|definitely|'ll) (?:definitely |certainly |gladly |highly )?(?:be back|come back|return|buy (?:\w+ )?again|order again|recommend)\b"
    r"|\bcan(?:'t|not) (?:be happier|wait|go wrong|beat|say enough|live without|recommend (?:\w+ )?enough)\b|\b(?:made|makes?) \w+ (?:\w+ )?easier\b|\bhelped\b")
CANNOT_PRAISE = re.compile(r"\b(?:can|could)(?:'t| ?not) (?:be happier|wait to|go wrong|beat|say enough|live without|ask for more|recommend (?:\w+ )?enough)\b")
CONTRAST = re.compile(r"\b(?:but|however|although|though|except|yet|lekin|par|magar)\b|[.!?;]+\s", re.I)
CLEAR = 0.05
# Typed without an apostrophe, "dont" and "wont" hide a negation from the lexicon.
BARE_NEGATION = re.compile(r"\b(do|does|did|is|was|would|could|should|have|has|ca|wo|are|were)nt\b")

_analyzer = SentimentIntensityAnalyzer()
_analyzer.lexicon.update(DOMAIN_WORDS)


def _clause_label(clause: str) -> int:
    if CANNOT_PRAISE.search(clause) or "to die for" in clause:
        return 1
    score = _analyzer.polarity_scores(clause)["compound"]
    satisfied = bool(SATISFIED.search(clause))
    negated = re.search(r"\b(?:not|never|won't|wouldn't|don't)\b", clause)
    if ADVERSE.search(clause) and (negated or not satisfied):
        return -1
    if satisfied and score > -0.5:
        return 1
    return 1 if score >= CLEAR else -1 if score <= -CLEAR else 0


def _text_label(text: str) -> str:
    normalized = " ".join(text.casefold().replace("’", "'").split())
    normalized = BARE_NEGATION.sub(r"\1n't", normalized)
    clauses = [part.strip() for part in CONTRAST.split(normalized) if part and part.strip()]
    labels = {_clause_label(clause) for clause in clauses}
    if {1, -1} <= labels:
        return "mixed"
    if -1 in labels:
        return "negative"
    if 1 in labels:
        return "positive"
    return "neutral"


def classify_sentiment(text: str, rating_score: float | None = None) -> str:
    """Label feedback; a customer's own rating (0 worst to 1 best) settles vague text.

    A clear high or low rating decides neutral and mixed wording. When the text
    says the opposite of the rating, the record is labelled mixed.
    """
    label = _text_label(text)
    if rating_score is None or 0.3 < rating_score < 0.7:
        return label
    rated = "positive" if rating_score >= 0.7 else "negative"
    if label in {rated, "neutral", "mixed"}:
        return rated
    return "mixed"
