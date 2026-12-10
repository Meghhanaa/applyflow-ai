from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.application import JobApplication
from app.models.automation import AutomationConfig
from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.models.user import User, UserIntegrationSettings
from app.services.form_intelligence import map_application_questions
from app.services.notification_service import create_notification
from app.services.playwright_applicator import inspect_and_fill_application_form
from app.services.resume_generator import generate_tailored_resume_for_job


def _standard_fallback_questions() -> list[dict[str, Any]]:
    return [
        {"name": "full_name", "label": "Full Name", "type": "text", "required": True},
        {"name": "email", "label": "Email Address", "type": "email", "required": True},
        {"name": "phone", "label": "Phone Number", "type": "tel", "required": True},
        {"name": "location", "label": "Current Location", "type": "text", "required": True},
        {"name": "total_experience_years", "label": "Total Work Experience (Years)", "type": "text", "required": True},
        {"name": "current_ctc", "label": "Current CTC", "type": "text", "required": False},
        {"name": "expected_ctc", "label": "Expected CTC", "type": "text", "required": True},
        {"name": "notice_period_days", "label": "Notice Period (Days)", "type": "text", "required": True},
        {"name": "work_authorization", "label": "Work Authorization Status", "type": "text", "required": True},
        {"name": "visa_sponsorship", "label": "Require Visa Sponsorship", "type": "text", "required": True},
        {"name": "linkedin_url", "label": "LinkedIn Profile", "type": "url", "required": False},
        {"name": "resume_file", "label": "Resume Attachment", "type": "file", "required": True},
    ]


async def process_job_application_pipeline(
    db: Session,
    user: User,
    profile: MasterProfile,
    job: JobPosting,
    mode_override: str | None = None,
    user_overrides: dict[str, str] | None = None,
    force_submit: bool = False,
) -> JobApplication:
    """
    Runs the complete job application workflow for a single job:
    1. Prevents duplicate applications.
    2. Checks eligibility & job validity.
    3. Generates a tailored JD-specific ATS resume + cover letter.
    4. Inspects & fills application form via Playwright (for live/sandbox portals) or form intelligence.
    5. Respects Automation Mode (DISCOVERY_ONLY, REVIEW_BEFORE_APPLY, FULL_AUTO) and CAPTCHA/safety rules.
    """
    config = db.query(AutomationConfig).filter(AutomationConfig.user_id == user.id).first()
    integration = db.query(UserIntegrationSettings).filter(UserIntegrationSettings.user_id == user.id).first()
    mode = mode_override or (config.mode if config else "REVIEW_BEFORE_APPLY")

    if job.is_expired or job.is_suspicious:
        raise ValueError("Cannot apply to an expired or suspicious job posting.")

    if job.match and not job.match.eligibility_passed:
        raise ValueError(f"Candidate is not eligible: {'; '.join(job.match.eligibility_gaps_json or [])}")

    app = (
        db.query(JobApplication)
        .filter(JobApplication.user_id == user.id, JobApplication.job_id == job.id)
        .first()
    )

    if app and app.status in ("SUBMITTED", "SHORTLISTED", "INTERVIEW", "OFFER"):
        # Duplicate application protection!
        return app
    if app and app.status == "SUBMISSION_UNCONFIRMED" and not force_submit:
        # The portal may already have our application; only an explicit user approval may retry.
        return app

    is_sandbox = job.source_platform == "sandbox_ats" or "/api/v1/sandbox/" in (job.apply_url or "")

    if not app:
        app = JobApplication(
            user_id=user.id,
            job_id=job.id,
            automation_mode=mode,
            submission_channel="SANDBOX_PORTAL" if is_sandbox else "PLAYWRIGHT_PORTAL",
            is_sandbox=is_sandbox,
            status="DISCOVERED",
        )
        db.add(app)
        db.flush()
    else:
        app.automation_mode = mode

    # Ensure JD-specific tailored resume exists
    resume = (
        db.query(GeneratedResume)
        .filter(GeneratedResume.user_id == user.id, GeneratedResume.job_id == job.id)
        .order_by(GeneratedResume.version_number.desc())
        .first()
    )
    if not resume:
        resume = await generate_tailored_resume_for_job(db, user, profile, job)

    app.resume_id = resume.id
    app.status = "RESUME_READY"
    db.commit()
    db.refresh(app)

    if mode == "DISCOVERY_ONLY" and not force_submit:
        return app

    should_submit = force_submit or (mode == "FULL_AUTO")
    # Safety check: external live submission only if explicitly enabled by user (sandbox always permitted)
    can_submit_target = is_sandbox or bool(integration and integration.allow_live_external_submit)

    if should_submit and not can_submit_target:
        # Prepare form mapping & pause in PENDING_REVIEW with clear notice
        mapped, unanswered = map_application_questions(
            _standard_fallback_questions(), profile, job, resume=resume, user_overrides=user_overrides
        )
        app.form_mapping_json = mapped
        app.unanswered_questions_json = unanswered
        app.status = "NEEDS_USER_INPUT" if unanswered else "PENDING_REVIEW"
        app.notes = (
            "External live auto-submission is disabled in Settings & Security. "
            "Enable 'Allow Live External Portal Submission' or review & submit manually."
        )
        create_notification(
            db,
            user,
            kind="MANUAL_INTERVENTION",
            title=f"Review Required: {job.title} at {job.company}",
            message=app.notes,
            action_url="/applications",
            entity_type="application",
            entity_id=app.id,
        )
        db.commit()
        db.refresh(app)
        return app

    # Execute Playwright form inspection & filling when URL is reachable HTTP(S)
    target_url = job.application_endpoint or job.apply_url
    if target_url and target_url.startswith(("http://", "https://")) and "manual-import.local" not in target_url:
        try:
            pw_res = await inspect_and_fill_application_form(
                application_id=app.id,
                job=job,
                profile=profile,
                resume=resume,
                submit=should_submit,
                user_overrides=user_overrides,
            )
        except Exception as exc:
            # Graceful fallback to structured form mapping if remote host blocks headless HTTP
            mapped, unanswered = map_application_questions(
                _standard_fallback_questions(), profile, job, resume=resume, user_overrides=user_overrides
            )
            app.form_mapping_json = mapped
            app.unanswered_questions_json = unanswered
            app.status = "FAILED" if should_submit else ("NEEDS_USER_INPUT" if unanswered else "PENDING_REVIEW")
            app.error_message = f"Portal automation error: {exc}"
            app.retry_count += 1
            create_notification(
                db,
                user,
                kind="APPLICATION_FAILED" if should_submit else "MANUAL_INTERVENTION",
                title=f"Attention Needed: {job.title} ({job.company})",
                message=app.error_message,
                action_url="/applications",
                entity_type="application",
                entity_id=app.id,
            )
            db.commit()
            db.refresh(app)
            return app

        app.form_mapping_json = pw_res.get("mapped_fields") or []
        app.unanswered_questions_json = pw_res.get("unanswered_questions") or []
        app.screenshot_path = pw_res.get("screenshot_path")
        outcome = pw_res["outcome"]
        if outcome != "SUBMITTED":
            # Keep the agent's step log for observability without implying a confirmation exists.
            app.confirmation_payload_json = {"agent_log": (pw_res.get("confirmation_payload") or {}).get("agent_log", [])}

        if outcome == "PAUSED_CAPTCHA":
            app.status = "PAUSED_CAPTCHA"
            app.error_message = pw_res.get("reason")
            create_notification(
                db,
                user,
                kind="MANUAL_INTERVENTION",
                title=f"CAPTCHA Detected: {job.title} at {job.company}",
                message=pw_res.get("reason") or "Manual verification required.",
                action_url="/applications",
                entity_type="application",
                entity_id=app.id,
            )
        elif outcome == "NEEDS_USER_INPUT":
            app.status = "NEEDS_USER_INPUT"
            app.notes = pw_res.get("reason")
            create_notification(
                db,
                user,
                kind="MANUAL_INTERVENTION",
                title=f"Missing Answers: {job.title} at {job.company}",
                message=pw_res.get("reason") or "Please answer required questions.",
                action_url="/applications",
                entity_type="application",
                entity_id=app.id,
            )
        elif outcome == "PENDING_REVIEW":
            app.status = "PENDING_REVIEW"
            app.notes = pw_res.get("reason")
        elif outcome == "SUBMISSION_UNCONFIRMED":
            # Submit was clicked but the portal gave no evidence. Never count this as submitted.
            app.status = "SUBMISSION_UNCONFIRMED"
            app.error_message = pw_res.get("reason")
            app.confirmation_payload_json = pw_res.get("confirmation_payload") or {}
            create_notification(
                db,
                user,
                kind="MANUAL_INTERVENTION",
                title=f"Please verify: {job.title} at {job.company}",
                message=pw_res.get("reason") or "Submission could not be confirmed.",
                action_url="/applications",
                entity_type="application",
                entity_id=app.id,
            )
        elif outcome == "SUBMITTED":
            app.status = "SUBMITTED"
            app.confirmation_id = pw_res.get("confirmation_id")
            app.confirmation_payload_json = pw_res.get("confirmation_payload") or {}
            app.applied_at = datetime.now(timezone.utc)
            app.follow_up_date = app.applied_at + timedelta(days=7)
            app.cover_letter_used = any(
                f.get("canonical_key") == "cover_letter" and f.get("status") == "MAPPED"
                for f in app.form_mapping_json
            )
            app.error_message = None
            create_notification(
                db,
                user,
                kind="APPLICATION_SUBMITTED",
                title=f"Application Submitted: {job.title}",
                message=f"Submitted to {job.company} (Confirmation ID: {app.confirmation_id}).",
                action_url="/applications",
                entity_type="application",
                entity_id=app.id,
            )
        else:
            app.status = "FAILED"
            app.error_message = pw_res.get("reason")
            app.retry_count += 1
            create_notification(
                db,
                user,
                kind="APPLICATION_FAILED",
                title=f"Submission Failed: {job.title}",
                message=app.error_message or "Unknown automation error.",
                action_url="/applications",
                entity_type="application",
                entity_id=app.id,
            )
    else:
        mapped, unanswered = map_application_questions(
            _standard_fallback_questions(), profile, job, resume=resume, user_overrides=user_overrides
        )
        app.form_mapping_json = mapped
        app.unanswered_questions_json = unanswered
        app.status = "NEEDS_USER_INPUT" if unanswered else "PENDING_REVIEW"
        app.notes = "Prepared tailored resume and form answers for manual/external submission."

    db.commit()
    db.refresh(app)
    return app

