"""Discovery intelligence: profile-driven queries, filters, fraud scoring, cross-platform identity.

Everything here is deterministic and explainable: each decision returns the reasons
that produced it so the UI/activity feed can show *why* a job was kept or dropped.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse

from app.services.skill_taxonomy import normalize_skill_name

# --------------------------------------------------------------------------------------
# Query generation
# --------------------------------------------------------------------------------------

_SENIORITY_WORDS = r"\b(senior|sr\.?|junior|jr\.?|lead|principal|staff|head|intern|associate|mid[- ]level|iii|ii|iv)\b"


def generate_search_queries(profile, max_queries: int = 6) -> list[str]:
    """Builds search keywords from the verified master profile, best signal first.

    Order: explicit preferred roles → headline → current/most recent titles → top evidenced skills.
    Seniority words are stripped from titles so boards with exact-match search still return results.
    """
    prefs = profile.preferences_json or {}
    candidates: list[str] = []
    candidates.extend(str(r) for r in (prefs.get("preferred_roles") or []) if r)
    if profile.headline:
        candidates.append(profile.headline)
    exps = sorted(profile.experiences, key=lambda e: (bool(e.is_current), e.start_date or ""), reverse=True)
    candidates.extend(e.title for e in exps[:2] if e.title)

    queries: list[str] = []
    seen: set[str] = set()
    for c in candidates:
        q = re.sub(r"[|,/(].*$", "", c)  # "Backend Engineer | Python" -> "Backend Engineer"
        q = re.sub(_SENIORITY_WORDS, " ", q, flags=re.I)
        q = re.sub(r"\s+", " ", q).strip(" -&")
        if q and q.lower() not in seen and len(q) <= 60:
            seen.add(q.lower())
            queries.append(q)

    # Skills ranked by evidence: listed skill (1) + used in a job (2 each) + used in a project (1 each)
    evidence: dict[str, int] = {}
    for s in profile.skills:
        k = normalize_skill_name(s.name)
        evidence[k] = evidence.get(k, 0) + 1
    for e in profile.experiences:
        for t in e.technologies_json or []:
            k = normalize_skill_name(t)
            evidence[k] = evidence.get(k, 0) + 2
    for p in profile.projects:
        for t in p.technologies_json or []:
            k = normalize_skill_name(t)
            evidence[k] = evidence.get(k, 0) + 1
    for skill, _ in sorted(evidence.items(), key=lambda kv: (-kv[1], kv[0])):
        if len(queries) >= max_queries:
            break
        if skill and skill.lower() not in seen:
            seen.add(skill.lower())
            queries.append(skill)
    return queries[:max_queries] or ["Software Engineer"]


# --------------------------------------------------------------------------------------
# Filters
# --------------------------------------------------------------------------------------

EXPERIENCE_LEVELS = ("intern", "entry", "mid", "senior", "lead", "executive")


def infer_experience_level(title: str, min_years: float | None = None) -> str:
    t = (title or "").lower()
    if re.search(r"\bintern(ship)?\b", t):
        return "intern"
    if re.search(r"\b(vp|vice president|director|head of|chief|cto|ceo)\b", t):
        return "executive"
    if re.search(r"\b(principal|staff|lead|architect|manager)\b", t):
        return "lead"
    if re.search(r"\b(senior|sr\.?)\b", t):
        return "senior"
    if re.search(r"\b(junior|jr\.?|graduate|entry|associate|new grad)\b", t):
        return "entry"
    if min_years is not None:
        if min_years >= 8:
            return "lead"
        if min_years >= 5:
            return "senior"
        if min_years <= 1:
            return "entry"
    return "mid"


@dataclass
class DiscoveryFilters:
    remote_only: bool = False
    locations: list[str] = field(default_factory=list)  # substring match against job location
    remote_ok: bool = True  # with `locations`, remote jobs still pass
    min_salary: float | None = None
    salary_currency: str | None = None
    experience_levels: list[str] = field(default_factory=list)  # subset of EXPERIENCE_LEVELS
    max_job_age_days: int | None = None
    exclude_companies: list[str] = field(default_factory=list)
    exclude_title_keywords: list[str] = field(default_factory=list)

    @classmethod
    def from_json(cls, data: dict | None) -> "DiscoveryFilters":
        data = data or {}
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in data.items() if k in known and v is not None})

    def to_json(self) -> dict[str, Any]:
        return {k: getattr(self, k) for k in self.__dataclass_fields__}

    def evaluate(self, raw_job, jd_min_years: float | None = None) -> tuple[bool, list[str]]:
        """Returns (keep, reasons_for_rejection). Unknown values (no salary, no date) never reject."""
        reasons: list[str] = []
        title = (raw_job.title or "").lower()
        company = (raw_job.company or "").lower()
        loc = (raw_job.location or "").lower()
        mode = (raw_job.work_mode or "").lower()
        is_remote = mode == "remote" or "remote" in loc or "anywhere" in loc

        if self.remote_only and not is_remote:
            reasons.append("Not remote (remote-only filter).")
        if self.locations and not self.remote_only:
            loc_hit = any(l.lower() in loc for l in self.locations if l)
            if not loc_hit and not (self.remote_ok and is_remote):
                reasons.append(f"Location '{raw_job.location or 'unspecified'}' not in preferred locations.")
        if self.exclude_companies and any(c.strip().lower() == company for c in self.exclude_companies):
            reasons.append(f"Company '{raw_job.company}' is excluded.")
        for kw in self.exclude_title_keywords:
            if kw and re.search(rf"\b{re.escape(kw.lower())}\b", title):
                reasons.append(f"Title contains excluded keyword '{kw}'.")
                break
        if self.min_salary is not None and raw_job.salary_max is not None:
            same_cur = (
                not self.salary_currency
                or not raw_job.salary_currency
                or self.salary_currency.upper() == raw_job.salary_currency.upper()
            )
            if same_cur and raw_job.salary_max < self.min_salary:
                reasons.append(
                    f"Max salary {raw_job.salary_currency or ''} {raw_job.salary_max:,.0f} below minimum {self.min_salary:,.0f}."
                )
        if self.experience_levels:
            level = infer_experience_level(raw_job.title or "", jd_min_years)
            if level not in self.experience_levels:
                reasons.append(f"Experience level '{level}' not in {self.experience_levels}.")
        if self.max_job_age_days and raw_job.posted_at:
            posted = raw_job.posted_at if raw_job.posted_at.tzinfo else raw_job.posted_at.replace(tzinfo=timezone.utc)
            if posted < datetime.now(timezone.utc) - timedelta(days=self.max_job_age_days):
                reasons.append(f"Posted more than {self.max_job_age_days} days ago.")
        return (not reasons), reasons


# --------------------------------------------------------------------------------------
# Fraud scoring
# --------------------------------------------------------------------------------------

_FRAUD_RULES: list[tuple[str, int, str]] = [
    (r"\b(registration|processing|training|onboarding|application)\s+fee\b|\bsecurity\s+deposit\b|\bpay\s+(to|before)\s+(apply|start)\b|\bupfront\s+payment\b", 60, "Requests a fee or deposit from the applicant"),
    (r"\bsend\s+(us\s+)?(your\s+)?(bank|account)\s+details\b|\bcopy\s+of\s+(your\s+)?(passport|national\s+id)\b", 50, "Requests banking or identity documents up front"),
    (r"\b(telegram|whatsapp|signal)\b.{0,40}\b(only|interview)\b", 35, "Interview/contact only via messaging app"),
    (r"\bguaranteed\s+(income|earnings|\$?\d)|\bearn\s+\$?\d{3,}\s*(per|/|a)\s*(day|hour)\b|\bwork\s+\d\s+hours?\s+(and\s+)?earn\b", 40, "Unrealistic or guaranteed earnings"),
    (r"\b(gift\s*cards?|cryptocurrency|bitcoin|usdt)\b.{0,60}\b(pay|purchase|buy|reimburs)", 45, "Payment via gift cards or crypto"),
    (r"\bno\s+interview\s+(needed|required)\b", 20, "Hiring without interview"),
    (r"\b(reshipping|package\s+forwarding|mystery\s+shopper)\b", 45, "Known scam job category"),
]
_FREE_MAIL = re.compile(r"[\w.+-]+@(gmail|yahoo|hotmail|outlook|protonmail|proton|aol|ymail)\.(com|me|in)\b", re.I)
_SHORTENER_HOSTS = re.compile(r"(^|\.)(bit\.ly|tinyurl\.com|t\.co|goo\.gl|forms\.gle|wa\.me|t\.me)$")


@dataclass
class FraudAssessment:
    score: int
    signals: list[str]

    @property
    def is_suspicious(self) -> bool:
        return self.score >= 50


def assess_fraud(title: str, company: str, description: str, apply_url: str | None) -> FraudAssessment:
    """Scores 0–100. >=50 is treated as suspicious and blocked from auto-apply."""
    blob = f"{title}\n{description}"
    score = 0
    signals: list[str] = []
    for pat, weight, label in _FRAUD_RULES:
        if re.search(pat, blob, re.I | re.S):
            score += weight
            signals.append(label)
    if _FREE_MAIL.search(description or ""):
        score += 15
        signals.append("Contact uses a free personal email domain")
    if len((description or "").strip()) < 200:
        score += 10
        signals.append("Very short job description")
    if apply_url:
        host = (urlparse(apply_url).hostname or "").lower()
        if _SHORTENER_HOSTS.search(host):
            score += 25
            signals.append(f"Application link uses a shortener/messaging host ({host})")
    if not company or company.strip().lower() in ("confidential", "unknown company"):
        score += 5
        signals.append("Employer not identified")
    return FraudAssessment(score=min(100, score), signals=signals)


# --------------------------------------------------------------------------------------
# Cross-platform identity (dedupe across sources)
# --------------------------------------------------------------------------------------

_COMPANY_SUFFIXES = r"\b(inc|incorporated|llc|ltd|limited|pvt|private|gmbh|corp|corporation|co|plc|sa|bv|ag|technologies|technology|labs|hq)\b\.?"
_TITLE_NOISE = r"\((m/w/d|f/m/d|m/f/d|w/m/d|all genders|remote|hybrid|onsite)\)|\b(remote|hybrid|onsite|full[- ]time|part[- ]time)\b"


def normalize_company(name: str | None) -> str:
    n = (name or "").lower()
    n = re.sub(_COMPANY_SUFFIXES, " ", n)
    n = re.sub(r"[^a-z0-9]+", " ", n)
    return re.sub(r"\s+", " ", n).strip()


def normalize_title(title: str | None) -> str:
    t = (title or "").lower()
    t = re.sub(_TITLE_NOISE, " ", t, flags=re.I)
    t = re.sub(r"\bsr\b\.?", "senior", t)
    t = re.sub(r"\bjr\b\.?", "junior", t)
    t = re.sub(r"\beng\b\.?", "engineer", t)
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def text_similarity(a: str, b: str) -> float:
    sa = set(re.findall(r"[a-z0-9]{3,}", (a or "").lower()))
    sb = set(re.findall(r"[a-z0-9]{3,}", (b or "").lower()))
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def is_cross_platform_duplicate(
    company_a: str, title_a: str, desc_a: str, company_b: str, title_b: str, desc_b: str
) -> bool:
    """Same employer + same normalized title, and descriptions overlap (or one is too short to compare)."""
    if not normalize_company(company_a) or normalize_company(company_a) != normalize_company(company_b):
        return False
    if normalize_title(title_a) != normalize_title(title_b):
        return False
    if min(len(desc_a or ""), len(desc_b or "")) < 300:
        return True
    return text_similarity(desc_a, desc_b) >= 0.6
