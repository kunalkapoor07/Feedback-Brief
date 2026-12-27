"""Evidence briefs and suggested follow-up checks for the records shown."""
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Theme:
    label: str
    pattern: str
    action: str
    measure: str
    owner: str


THEMES = (
    Theme("Setup permissions", r"permission|bank (?:account|connection)|checklist",
          "Test whether explaining the required access before setup helps users complete the connection.",
          "Track setup completion and permission-related support requests.", "Product"),
    Theme("Imports and exports", r"\bcsv\b|export|reference column|time zones?|\butc\b",
          "Reproduce the export or import with a known fixture and compare the columns, dates and totals.",
          "Count missing fields and differences between expected and exported totals.", "Engineering"),
    Theme("Payment and invoices", r"payment|receipt|charged?|billing|card|invoice",
          "Trace the reported payment or invoice flow across its status changes using a test account.",
          "Track incorrect final statuses and duplicate or missing confirmations.", "Engineering"),
    Theme("Access and collaboration", r"invites?|invitations?|approv|viewer|roles?|reviewer",
          "Walk through the reported task with each role and identify where ownership or access becomes unclear.",
          "Track task completion and requests for access help.", "Product"),
    Theme("Mobile usability", r"mobile|phone|small screen|rotate|responsive",
          "Reproduce the reported task on a narrow viewport with the same inputs.",
          "Record completion rate and controls that are hidden or hard to reach.", "Design"),
)


def compact_excerpt(text: str, limit: int = 180) -> str:
    normalized = " ".join(text.split())
    if len(normalized) <= limit:
        return normalized
    return normalized[:limit - 1].rsplit(" ", 1)[0] + "…"


def build_brief(sources: list[dict]) -> dict:
    if not sources:
        return {"summary": [], "actions": []}
    summary = [
        {"text": compact_excerpt(source["text"]), "citations": [source["id"]]}
        for source in sources[:3]
    ]
    ranked = []
    for theme in THEMES:
        matching = [source["id"] for source in sources if re.search(theme.pattern, source["text"], re.I)]
        if matching:
            ranked.append((theme, matching))
    ranked.sort(key=lambda item: -len(item[1]))
    # A single incidental word should not add a competing action when
    # multiple records point to a stronger theme.
    if ranked and len(ranked[0][1]) > 1:
        ranked = [item for item in ranked if len(item[1]) > 1]
    actions = [
        {"title": theme.label, "action": theme.action, "measure": theme.measure,
         "owner": theme.owner, "citations": citations}
        for theme, citations in ranked[:2]
    ]
    if not actions:
        actions.append({
            "title": "Verify the reported behavior",
            "action": "Reproduce the task described in the linked feedback and log what happens before changing it.",
            "measure": "Record whether the behavior is reproducible and how many distinct reports mention it in a wider review.",
            "owner": "Support",
            "citations": [sources[0]["id"]],
        })
    return {"summary": summary, "actions": describe_actions(actions, sources, "rules")}


ACTION_OWNERS = ("Product", "Engineering", "Design", "Support", "Operations", "Analytics")


def describe_actions(actions: list[dict], sources: list[dict], method: str) -> list[dict]:
    """Count distinct users in the linked evidence only."""
    users = {row["id"]: row.get("user") for row in sources}
    return [
        {**item, "method": method,
         "distinct_users": len({users[ref] for ref in item["citations"] if users.get(ref)})}
        for item in actions
    ]


def validate_claims(payload, allowed_ids: set[str]) -> list[dict]:
    claims = payload.get("claims") if isinstance(payload, dict) else None
    if not isinstance(claims, list) or not 1 <= len(claims) <= 3:
        return []
    output = []
    for claim in claims:
        if not isinstance(claim, dict):
            return []
        text = claim.get("text")
        citations = claim.get("citations")
        if (not isinstance(text, str) or not text.strip() or len(text) > 500 or re.search(r"\d", text)
                or not isinstance(citations, list) or not 1 <= len(citations) <= 4
                or any(not isinstance(ref, str) or ref not in allowed_ids for ref in citations)):
            return []
        output.append({"text": text.strip(), "citations": list(dict.fromkeys(citations))})
    return output



def validate_actions(payload, allowed_ids: set[str]) -> list[dict]:
    """Reject malformed or uncited AI recommendations independently of valid findings."""
    actions = payload.get("actions") if isinstance(payload, dict) else None
    if not isinstance(actions, list) or len(actions) > 3:
        return []
    output = []
    for item in actions:
        if not isinstance(item, dict):
            return []
        refs = item.get("citations")
        if (not isinstance(refs, list) or not 1 <= len(refs) <= 4
                or any(not isinstance(ref, str) or ref not in allowed_ids for ref in refs)):
            return []
        result = {}
        for key, maximum in (("title", 100), ("action", 500), ("measure", 300)):
            value = item.get(key)
            if not isinstance(value, str) or not value.strip() or len(value) > maximum:
                return []
            result[key] = value.strip()
        result["citations"] = list(dict.fromkeys(refs))
        owner = item.get("owner")
        result["owner"] = owner if owner in ACTION_OWNERS else "Unassigned"
        output.append(result)
    return output
