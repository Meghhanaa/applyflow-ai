"""Stable entry point for browser-based application filling.

Delegates to the adaptive ApplicationAgent (portal adapters, multi-step forms, evidence-based
submission verification). Kept so existing imports and the return contract are unchanged.

Outcomes: PAUSED_CAPTCHA | NEEDS_USER_INPUT | PENDING_REVIEW | SUBMITTED | SUBMISSION_UNCONFIRMED | FAILED
"""
from __future__ import annotations

from typing import Any

from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.services.application_agent import ApplicationAgent

# Kept for backwards compatibility with code that imported it; detection now lives in application_agent.
CAPTCHA_SIGNALS = [
    "g-recaptcha",
    "hcaptcha",
    "cf-turnstile",
    "data-captcha-gate",
    "verify you are human",
    "i am not a robot",
    "enter the otp",
    "one-time verification code",
]


async def inspect_and_fill_application_form(
    application_id: str,
    job: JobPosting,
    profile: MasterProfile,
    resume: GeneratedResume | None,
    submit: bool = False,
    user_overrides: dict[str, str] | None = None,
) -> dict[str, Any]:
    target_url = job.application_endpoint or job.apply_url
    agent = ApplicationAgent(application_id, job, profile, resume, user_overrides=user_overrides)
    return await agent.run(target_url, submit=submit)
