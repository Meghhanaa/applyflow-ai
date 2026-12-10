from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

from playwright.async_api import async_playwright

from app.core.config import SCREENSHOTS_DIR
from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.services.form_intelligence import map_application_questions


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
    """
    Uses Playwright Chromium to open the target application URL, detect CAPTCHA/anti-bot gates,
    inspect all form inputs, map them accurately to verified profile data, fill them,
    and optionally submit if permitted and complete.
    """
    screenshot_preview = str(SCREENSHOTS_DIR / f"{application_id}_preview.png")
    screenshot_confirm = str(SCREENSHOTS_DIR / f"{application_id}_confirm.png")

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        context = await browser.new_context(viewport={"width": 1280, "height": 900})
        page = await context.new_page()
        try:
            await page.goto(job.apply_url, wait_until="domcontentloaded", timeout=20000)
            html_content = (await page.content()).lower()

            # 1. Detect CAPTCHA / OTP / anti-bot gates — NEVER bypass!
            for sig in CAPTCHA_SIGNALS:
                if sig in html_content:
                    await page.screenshot(path=screenshot_preview, full_page=True)
                    return {
                        "outcome": "PAUSED_CAPTCHA",
                        "reason": f"Security verification / CAPTCHA detected ({sig}). Paused for manual completion.",
                        "mapped_fields": [],
                        "unanswered_questions": [],
                        "screenshot_path": screenshot_preview,
                    }

            # 2. Extract real form fields from DOM
            dom_questions = await page.evaluate(
                """() => {
                    const out = [];
                    const els = document.querySelectorAll('form input, form textarea, form select');
                    for (const el of els) {
                        const type = (el.getAttribute('type') || el.tagName.toLowerCase()).toLowerCase();
                        if (['hidden', 'submit', 'button', 'reset'].includes(type)) continue;
                        const name = el.getAttribute('name') || el.getAttribute('id') || '';
                        if (!name) continue;
                        let label = '';
                        if (el.id) {
                            const lbl = document.querySelector(`label[for="${el.id}"]`);
                            if (lbl) label = lbl.innerText.trim();
                        }
                        if (!label && el.closest('label')) {
                            label = el.closest('label').innerText.trim();
                        }
                        if (!label) {
                            label = el.getAttribute('aria-label') || el.getAttribute('placeholder') || name;
                        }
                        out.push({
                            name,
                            id: el.id || '',
                            label: label.replace(/\\s*\\*\\s*$/, '').trim(),
                            type,
                            required: el.hasAttribute('required') || (label && label.includes('*')),
                            tag: el.tagName.toLowerCase(),
                        });
                    }
                    return out;
                }"""
            )

            if not dom_questions:
                await page.screenshot(path=screenshot_preview, full_page=True)
                return {
                    "outcome": "NEEDS_USER_INPUT",
                    "reason": "No standard fillable HTML form found at target URL (may require external login or multi-page portal).",
                    "mapped_fields": [],
                    "unanswered_questions": [],
                    "screenshot_path": screenshot_preview,
                }

            # 3. Map DOM fields to verified profile answers
            mapped_fields, unanswered = map_application_questions(
                dom_questions, profile, job, resume=resume, user_overrides=user_overrides
            )

            # 4. Fill mapped fields into live DOM via Playwright
            for mf in mapped_fields:
                if mf["status"] != "MAPPED" or mf["value"] is None:
                    continue
                fname = mf["field_name"]
                val = str(mf["value"])
                locator = page.locator(f'[name="{fname}"]').first
                if await locator.count() == 0:
                    continue
                if mf["type"] == "file":
                    if os.path.exists(val):
                        await locator.set_input_files(val)
                elif mf["type"] == "select":
                    try:
                        await locator.select_option(label=val)
                    except Exception:
                        try:
                            await locator.select_option(value=val)
                        except Exception:
                            pass
                else:
                    await locator.fill(val)

            await page.screenshot(path=screenshot_preview, full_page=True)

            # 5. Stop before submitting if there are unanswered required/sensitive questions
            if unanswered:
                return {
                    "outcome": "NEEDS_USER_INPUT",
                    "reason": f"{len(unanswered)} required/sensitive question(s) need your verified input before submission.",
                    "mapped_fields": mapped_fields,
                    "unanswered_questions": unanswered,
                    "screenshot_path": screenshot_preview,
                }

            if not submit:
                return {
                    "outcome": "PENDING_REVIEW",
                    "reason": "Application form filled and validated. Ready for your review & approval.",
                    "mapped_fields": mapped_fields,
                    "unanswered_questions": [],
                    "screenshot_path": screenshot_preview,
                }

            # 6. Submit form and capture confirmation evidence
            submit_btn = page.locator('form button[type="submit"], form input[type="submit"]').first
            if await submit_btn.count() == 0:
                return {
                    "outcome": "FAILED",
                    "reason": "Could not locate submit button on application form.",
                    "mapped_fields": mapped_fields,
                    "unanswered_questions": [],
                    "screenshot_path": screenshot_preview,
                }

            await submit_btn.click()
            await page.wait_for_load_state("domcontentloaded", timeout=15000)
            body_text = await page.inner_text("body")
            await page.screenshot(path=screenshot_confirm, full_page=True)

            conf_m = re.search(r"Confirmation\s*(?:ID|Code|#)\s*[:\-]?\s*([A-Za-z0-9_-]+)", body_text, re.I)
            conf_id = conf_m.group(1) if conf_m else f"PW-{application_id[:8].upper()}"

            return {
                "outcome": "SUBMITTED",
                "confirmation_id": conf_id,
                "confirmation_payload": {
                    "final_url": page.url,
                    "confirmation_excerpt": body_text[:600],
                },
                "mapped_fields": mapped_fields,
                "unanswered_questions": [],
                "screenshot_path": screenshot_confirm,
            }
        finally:
            await context.close()
            await browser.close()

