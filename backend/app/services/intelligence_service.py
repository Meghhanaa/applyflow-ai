from __future__ import annotations

from collections import Counter
from typing import Any

from sqlalchemy.orm import Session

from app.models.application import JobApplication
from app.models.job import JobMatch, JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.models.user import User, UserIntegrationSettings
from app.services.llm_client import LLMClient
from app.services.skill_taxonomy import normalize_skill_name


def compute_dashboard_summary(db: Session, user: User) -> dict[str, Any]:
    jobs = db.query(JobPosting).filter(JobPosting.user_id == user.id).all()
    matches = db.query(JobMatch).filter(JobMatch.user_id == user.id).all()
    apps = db.query(JobApplication).filter(JobApplication.user_id == user.id).all()
    resumes = db.query(GeneratedResume).filter(GeneratedResume.user_id == user.id).all()

    matching_jobs = sum(1 for m in matches if m.classification in ("EXCELLENT_MATCH", "GOOD_MATCH") and m.eligibility_passed)
    excellent_jobs = sum(1 for m in matches if m.classification == "EXCELLENT_MATCH" and m.eligibility_passed)
    status_counts = Counter(a.status for a in apps)

    return {
        "total_jobs_discovered": len(jobs),
        "jobs_matching_profile": matching_jobs,
        "excellent_matches": excellent_jobs,
        "resumes_generated": len(resumes),
        "applications_submitted": status_counts.get("SUBMITTED", 0) + status_counts.get("SHORTLISTED", 0) + status_counts.get("INTERVIEW", 0) + status_counts.get("OFFER", 0),
        "applications_pending_review": status_counts.get("PENDING_REVIEW", 0) + status_counts.get("NEEDS_USER_INPUT", 0) + status_counts.get("PAUSED_CAPTCHA", 0) + status_counts.get("SUBMISSION_UNCONFIRMED", 0),
        "applications_unconfirmed": status_counts.get("SUBMISSION_UNCONFIRMED", 0),
        "applications_failed": status_counts.get("FAILED", 0),
        "shortlisted_applications": status_counts.get("SHORTLISTED", 0),
        "interview_invitations": status_counts.get("INTERVIEW", 0),
        "rejected_applications": status_counts.get("REJECTED", 0),
        "offers": status_counts.get("OFFER", 0),
        "duplicate_jobs_avoided": sum(1 for j in jobs if j.is_duplicate),
    }


def compute_ai_intelligence(db: Session, user: User, profile: MasterProfile) -> dict[str, Any]:
    jobs = db.query(JobPosting).filter(JobPosting.user_id == user.id).all()
    apps = db.query(JobApplication).filter(JobApplication.user_id == user.id).all()

    user_skills_lower = {normalize_skill_name(s.name).lower() for s in profile.skills}
    demand_counter: Counter[str] = Counter()
    missing_counter: Counter[str] = Counter()
    category_scores: dict[str, list[int]] = {}

    for j in jobs:
        jd = j.jd_analysis_json or {}
        cat = jd.get("role_category") or "Software Development Engineer"
        if j.match:
            category_scores.setdefault(cat, []).append(j.match.overall_score)
        for sk in [*(jd.get("mandatory_skills") or []), *(jd.get("preferred_skills") or [])]:
            canon = normalize_skill_name(sk)
            demand_counter[canon] += 1
            if canon.lower() not in user_skills_lower:
                missing_counter[canon] += 1

    top_categories = [
        {
            "category": cat,
            "avg_match_score": round(sum(scores) / len(scores)),
            "job_count": len(scores),
        }
        for cat, scores in category_scores.items()
    ]
    top_categories.sort(key=lambda x: (x["avg_match_score"], x["job_count"]), reverse=True)

    # Outcome tracking by role category
    jobs_map = {j.id: j for j in jobs}
    positive_outcomes = Counter()
    total_by_cat = Counter()
    for a in apps:
        j = jobs_map.get(a.job_id)
        if not j:
            continue
        cat = (j.jd_analysis_json or {}).get("role_category") or "General"
        total_by_cat[cat] += 1
        if a.status in ("SHORTLISTED", "INTERVIEW", "OFFER"):
            positive_outcomes[cat] += 1

    outcome_patterns = [
        {
            "category": cat,
            "applications": total_by_cat[cat],
            "positive_outcomes": positive_outcomes[cat],
            "conversion_rate": round((positive_outcomes[cat] / total_by_cat[cat]) * 100) if total_by_cat[cat] else 0,
        }
        for cat in total_by_cat
    ]

    # Advisory master resume improvement tips (never modifies profile)
    advisory_tips: list[str] = []
    if not profile.summary:
        advisory_tips.append("Add a concise 2-3 sentence Master Profile summary highlighting your core stack and domain impact.")
    if profile.experiences and not any(e.achievements_json for e in profile.experiences):
        advisory_tips.append("Add measurable achievements (%, latency reduction, revenue/scale metrics) to your work experiences.")
    if len(profile.projects) < 2:
        advisory_tips.append("Add 2+ verified technical projects with GitHub/live URLs to boost project-heavy JD scores.")
    if missing_counter:
        top_missing = [k for k, _ in missing_counter.most_common(3)]
        advisory_tips.append(f"High market demand skills missing from your profile: {', '.join(top_missing)}. Consider learning or adding them if already known.")
    if not advisory_tips:
        advisory_tips.append("Your master profile is well-structured and strongly aligned with discovered JDs.")

    suggested_roles = [c["category"] for c in top_categories[:3]]

    return {
        "top_matching_categories": top_categories[:5],
        "frequently_requested_skills": [{"skill": k, "count": v} for k, v in demand_counter.most_common(10)],
        "skills_to_learn": [{"skill": k, "demand_count": v} for k, v in missing_counter.most_common(6)],
        "recommended_new_roles": suggested_roles,
        "outcome_patterns": outcome_patterns,
        "master_resume_recommendations": advisory_tips,
        "modifies_master_profile": False,
    }


async def generate_interview_prep(
    db: Session,
    user: User,
    profile: MasterProfile,
    job: JobPosting,
) -> dict[str, Any]:
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    llm_client = LLMClient(integration)

    jd = job.jd_analysis_json or {}
    mandatory = jd.get("mandatory_skills") or []
    matched = job.match.matched_skills_json if job.match else []
    missing = job.match.missing_skills_json if job.match else []

    if llm_client.is_external_llm_active:
        llm_prep = await llm_client.complete_json(
            system_prompt=(
                "Create a targeted interview preparation pack grounded ONLY in the job description and the candidate's verified projects/experiences. "
                "Return JSON: {technical_topics (list), behavioral_prompts (list), project_talking_points (list), gap_mitigation_strategy (list), questions_to_ask_interviewer (list)}."
            ),
            user_prompt=(
                f"Role: {job.title} at {job.company}\n"
                f"Mandatory Skills: {mandatory}\n"
                f"Matched Skills: {matched}\n"
                f"Missing Skills: {missing}\n"
                f"Candidate Experiences: {[(e.title, e.company, e.achievements_json) for e in profile.experiences[:3]]}\n"
                f"Candidate Projects: {[(p.name, p.technologies_json, p.achievements_json) for p in profile.projects[:3]]}"
            ),
        )
        if llm_prep:
            llm_prep["ai_engine_used"] = f"{llm_client.provider}:{llm_client.model}"
            llm_prep["job_title"] = job.title
            llm_prep["company"] = job.company
            return llm_prep

    # Deterministic structured prep pack grounded in actual profile + JD
    project_points = []
    for p in profile.projects[:3]:
        project_points.append(
            f"Walk through '{p.name}' ({', '.join(p.technologies_json or [])}): architecture choices, trade-offs, and verified outcome ({(p.achievements_json or ['end-to-end delivery'])[0]})."
        )
    for e in profile.experiences[:2]:
        project_points.append(
            f"At {e.company} ({e.title}): explain your work with {', '.join(e.technologies_json or [])} and measurable impact."
        )

    return {
        "job_title": job.title,
        "company": job.company,
        "ai_engine_used": "deterministic-nlp",
        "technical_topics": [f"Deep-dive on {sk}: production patterns, edge cases, and scaling." for sk in (mandatory or matched)[:6]],
        "behavioral_prompts": [
            "Describe a challenging production bug you diagnosed and resolved using STAR (Situation, Task, Action, Result).",
            "Tell me about a system design trade-off you made under tight latency or delivery constraints.",
            "How do you ensure code quality, automated testing, and reliability in your engineering workflow?",
        ],
        "project_talking_points": project_points or ["Prepare 2 concise STAR stories from your verified engineering work."],
        "gap_mitigation_strategy": (
            [f"Review core concepts and build a small hands-on proof-of-concept in '{sk}' before the technical screen." for sk in missing[:4]]
            if missing
            else ["Strong skill coverage across mandatory requirements; focus on system design depth."]
        ),
        "questions_to_ask_interviewer": [
            f"What are the biggest technical challenges the {job.title} team at {job.company} is solving over the next 6 months?",
            "How does the team measure success and engineering reliability in the first 90 days?",
        ],
    }

