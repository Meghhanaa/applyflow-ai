"""Adaptive application agent with a portal adapter architecture.

Flow for every application:
  adapter.select(url) → adapter.prepare_url → open page → [login wall? CAPTCHA?] →
  loop (≤ MAX_STEPS): extract form schema → map to verified answers (form_intelligence) →
                      fill (text / select / radio / checkbox / combobox / file) → validate →
                      next step OR (review: stop) OR (submit → verify evidence)

Honesty rules enforced here:
  * SUBMITTED only with *new* confirmation evidence after the submit click (success text that
    was not on the page before, a provider confirmation URL, or a confirmation id).
  * No evidence → SUBMISSION_UNCONFIRMED (never invents a confirmation id).
  * Visible CAPTCHA / OTP / human verification at any step → PAUSED_CAPTCHA.
  * Password field (account wall), legal declarations, consent boxes, sensitive or unmapped
    required questions → NEEDS_USER_INPUT. Nothing is guessed.
"""
from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from app.core.config import RESUMES_DIR, SCREENSHOTS_DIR
from app.models.job import JobPosting
from app.models.profile import MasterProfile
from app.models.resume import GeneratedResume
from app.services.form_intelligence import map_application_questions

logger = logging.getLogger("karyntra.application_agent")

MAX_STEPS = 8
CONFIRM_WAIT_S = 12

# ----------------------------------------------------------------------------- detection

HUMAN_VERIFICATION_TEXT = re.compile(
    r"verify (that )?you are (a )?human|i('| a)?m not a robot|security check|complete the captcha"
    r"|enter the (otp|code we sent|verification code)|one[- ]time (password|verification code)"
    r"|we sent (you )?a (verification )?code|press (and|&) hold",
    re.I,
)
VISIBLE_CHALLENGE_SELECTORS = [
    "[data-captcha-gate]",
    "iframe[src*='recaptcha/api2/anchor']",
    "iframe[src*='recaptcha/enterprise/anchor']",
    "iframe[src*='api2/bframe']",
    "iframe[src*='hcaptcha.com']",
    "iframe[src*='challenges.cloudflare.com']",
    ".cf-turnstile",
    ".h-captcha",
    "input[autocomplete='one-time-code']",
]
SUCCESS_TEXT = re.compile(
    r"thank(s| you)( so much)? for (applying|your application|submitting)"
    r"|application (has been |was )?(successfully )?(received|submitted|sent|recorded)"
    r"|we('ve| have) received your application|your application (is|has been) (complete|submitted|received)"
    r"|successfully applied|application received",
    re.I,
)
CONFIRMATION_ID = re.compile(
    r"(?:confirmation|reference|application)\s*(?:id|code|number|no\.?|#)\s*[:#\-]?\s*([A-Za-z0-9][A-Za-z0-9_-]{3,})",
    re.I,
)
CONSENT_LABEL = re.compile(
    r"\b(i\s+(hereby\s+)?(agree|consent|certify|acknowledge|declare|confirm|accept|understand))\b|privacy\s+(policy|notice)"
    r"|terms\s+(and|&)\s+conditions|true\s+and\s+(accurate|complete)|background\s+check|gdpr|data\s+processing",
    re.I,
)
NEXT_TEXT = re.compile(r"^\s*(next|continue|save\s*(and|&)\s*continue|proceed|next\s+step)\b", re.I)
SUBMIT_TEXT = re.compile(r"^\s*(submit(\s+(my\s+)?application)?|send\s+application|apply(\s+now)?|finish|complete\s+application)\s*$", re.I)
APPLY_ENTRY_TEXT = re.compile(r"^\s*(apply(\s+(now|for\s+this\s+(job|position|role)|here|online))?|i'?m\s+interested)\s*$", re.I)


# ----------------------------------------------------------------------------- adapters

@dataclass
class PortalAdapter:
    """Per-portal knowledge. Generic behaviour lives in ApplicationAgent; adapters override hints."""

    name: str = "generic"
    host_patterns: tuple[str, ...] = ()
    form_root_selectors: tuple[str, ...] = ("form",)
    submit_selectors: tuple[str, ...] = ("form button[type='submit']", "form input[type='submit']")
    next_selectors: tuple[str, ...] = ()
    confirmation_url_patterns: tuple[str, ...] = ()
    extra_success_text: tuple[str, ...] = ()

    def matches(self, url: str) -> bool:
        host = (urlparse(url).hostname or "").lower()
        return any(re.search(p, host) or re.search(p, url) for p in self.host_patterns)

    def prepare_url(self, url: str) -> str:
        return url

    def is_confirmation_url(self, url: str) -> bool:
        return any(re.search(p, url, re.I) for p in self.confirmation_url_patterns)


class GreenhouseAdapter(PortalAdapter):
    def __init__(self) -> None:
        super().__init__(
            name="greenhouse",
            host_patterns=(r"greenhouse\.io$", r"gh_jid="),
            form_root_selectors=("#application-form", "form#application_form", "#application form", "form"),
            submit_selectors=("#submit_app", "button[type='submit']", "input[type='submit']"),
            confirmation_url_patterns=(r"/confirmation\b", r"[?&]submitted=true"),
            extra_success_text=("Thank you for applying",),
        )


class LeverAdapter(PortalAdapter):
    def __init__(self) -> None:
        super().__init__(
            name="lever",
            host_patterns=(r"jobs(\.eu)?\.lever\.co$",),
            form_root_selectors=("form#application-form", "#application-form", "form"),
            submit_selectors=("#btn-submit", "button[type='submit']"),
            confirmation_url_patterns=(r"/thanks\b",),
            extra_success_text=("Application submitted",),
        )

    def prepare_url(self, url: str) -> str:
        m = re.match(r"^(https://jobs(?:\.eu)?\.lever\.co/[^/]+/[0-9a-f-]{36})/?(\?.*)?$", url)
        return f"{m.group(1)}/apply" if m else url


class AshbyAdapter(PortalAdapter):
    def __init__(self) -> None:
        super().__init__(
            name="ashby",
            host_patterns=(r"jobs\.ashbyhq\.com$", r"ashby_jid="),
            form_root_selectors=("form", "[class*='application-form']", "main"),
            submit_selectors=("button:has-text('Submit Application')", "button[type='submit']"),
            confirmation_url_patterns=(r"/application/?(\?.*)?#?.*submitted",),
            extra_success_text=("Thanks for applying", "Your application was successfully submitted"),
        )

    def prepare_url(self, url: str) -> str:
        m = re.match(r"^(https://jobs\.ashbyhq\.com/[^/]+/[0-9a-f-]{36})/?(\?.*)?$", url)
        return f"{m.group(1)}/application" if m else url


class SandboxAdapter(PortalAdapter):
    def __init__(self) -> None:
        super().__init__(
            name="sandbox_ats",
            host_patterns=(r"/api/v1/sandbox/apply/",),
            form_root_selectors=("form",),
            submit_selectors=("form button[type='submit']",),
            extra_success_text=("Application Received",),
        )


ADAPTERS: list[PortalAdapter] = [SandboxAdapter(), GreenhouseAdapter(), LeverAdapter(), AshbyAdapter()]


def select_adapter(url: str) -> PortalAdapter:
    for a in ADAPTERS:
        if a.matches(url):
            return a
    return PortalAdapter()


# ----------------------------------------------------------------------------- schema

@dataclass
class FormField:
    key: str  # data-karyntra-field marker (stable within a page load)
    name: str  # stable identity across runs: name → id → key
    label: str
    type: str  # text|email|tel|url|number|date|textarea|select|radio|checkbox|file|combobox
    required: bool
    options: list[str] = field(default_factory=list)
    multi: bool = False  # checkbox group / multi-select

    def as_question(self) -> dict[str, Any]:
        return {"name": self.name, "label": self.label, "type": self.type, "required": self.required}


EXTRACT_FIELDS_JS = r"""
(rootSelectors) => {
  let root = null;
  for (const sel of rootSelectors) {
    const cands = Array.from(document.querySelectorAll(sel));
    // choose the candidate with the most fields
    let best = null, bestN = 0;
    for (const c of cands) { const n = c.querySelectorAll('input,textarea,select,[role="combobox"]').length; if (n > bestN) { best = c; bestN = n; } }
    if (best && bestN > 0) { root = best; break; }
  }
  root = root || document.body;
  const txt = (el) => (el ? (el.innerText || el.textContent || '') : '').replace(/\s+/g, ' ').trim();
  const visible = (el) => {
    const s = getComputedStyle(el); const r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && (r.width > 0 || r.height > 0);
  };
  const containerOf = (el) => el.closest('fieldset, [role="radiogroup"], [role="group"], .field, .form-group, .application-question, .application-field, [class*="question"], [class*="Field"], [class*="field"], li');
  const ownLabel = (el) => {
    let t = '';
    if (el.id) { const l = document.querySelector('label[for="' + CSS.escape(el.id) + '"]'); if (l) t = txt(l); }
    if (!t && el.closest('label')) t = txt(el.closest('label'));
    if (!t && el.getAttribute('aria-labelledby')) t = el.getAttribute('aria-labelledby').split(/\s+/).map(id => txt(document.getElementById(id))).join(' ');
    if (!t) t = el.getAttribute('aria-label') || '';
    return t;
  };
  const questionLabel = (el) => {
    const c = containerOf(el);
    if (!c) return '';
    const legend = c.querySelector('legend');
    if (legend) return txt(legend);
    if (c.getAttribute('aria-label')) return c.getAttribute('aria-label');
    if (c.getAttribute('aria-labelledby')) return txt(document.getElementById(c.getAttribute('aria-labelledby')));
    const l = Array.from(c.querySelectorAll('label, .label, [class*="label"], [class*="Label"]')).find(x => !x.contains(el) && !x.querySelector('input'));
    return l ? txt(l) : '';
  };
  const fields = []; const groups = {}; let i = 0; let hasPassword = false;
  for (const el of root.querySelectorAll('input, textarea, select, [role="combobox"]')) {
    const tag = el.tagName.toLowerCase();
    let type = tag === 'input' ? (el.getAttribute('type') || 'text').toLowerCase() : tag;
    if (el.getAttribute('role') === 'combobox' && tag !== 'select') type = 'combobox';
    if (type === 'password') { if (visible(el)) hasPassword = true; continue; }
    if (['hidden', 'submit', 'button', 'reset', 'image', 'search'].includes(type)) continue;
    if (type !== 'file' && type !== 'radio' && type !== 'checkbox' && !visible(el)) continue;
    if (el.disabled || el.readOnly) continue;
    const key = 'kf' + (i++);
    el.setAttribute('data-karyntra-field', key);
    const name = el.getAttribute('name') || el.id || key;
    const req = el.required || el.getAttribute('aria-required') === 'true';
    if (type === 'radio' || type === 'checkbox') {
      const gname = el.getAttribute('name') || key;
      const optLabel = ownLabel(el) || el.value || '';
      if (!groups[gname]) {
        groups[gname] = { key, name: gname, label: questionLabel(el) || optLabel, type, required: req, options: [], option_keys: [], multi: false };
        fields.push(groups[gname]);
      }
      const g = groups[gname];
      g.options.push(optLabel); g.option_keys.push(key); g.required = g.required || req;
      if (type === 'checkbox' && g.options.length > 1) g.multi = true;
      continue;
    }
    let label = ownLabel(el) || questionLabel(el) || el.getAttribute('placeholder') || name;
    const starred = /\*\s*$/.test(label) || /\*\s*$/.test(questionLabel(el));
    let options = [];
    if (tag === 'select') options = Array.from(el.options).map(o => o.label.trim()).filter(o => o && !/^(select|choose|--|please select)/i.test(o));
    fields.push({ key, name, label, type: tag === 'textarea' ? 'textarea' : type, required: req || starred, options, option_keys: [], multi: tag === 'select' && el.multiple });
  }
  for (const f of fields) {
    if (f.type === 'checkbox' && f.options.length === 1 && (!f.label || f.label === f.options[0])) f.label = f.options[0];
    f.label = (f.label || f.name).replace(/\s*\*\s*$/, '').replace(/\s+/g, ' ').trim().slice(0, 300);
  }
  return { fields, hasPassword, url: location.href };
}
"""

VISIBLE_ERRORS_JS = r"""
() => {
  const out = [];
  const vis = (el) => { const r = el.getBoundingClientRect(); const s = getComputedStyle(el); return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  for (const el of document.querySelectorAll('[aria-invalid="true"]')) {
    if (!vis(el)) continue;
    out.push('Invalid field: ' + (el.getAttribute('aria-label') || el.getAttribute('name') || el.id || 'unnamed'));
  }
  for (const el of document.querySelectorAll('[role="alert"], .error, .field-error, .error-message, [class*="error-message"], [class*="errorMessage"]')) {
    const t = (el.innerText || '').trim();
    if (t && t.length < 300 && vis(el)) out.push(t);
  }
  for (const el of document.querySelectorAll('[data-karyntra-field]')) {
    if (el.willValidate && !el.checkValidity() && vis(el)) out.push('Browser validation: ' + (el.getAttribute('name') || el.id) + ' — ' + el.validationMessage);
  }
  return Array.from(new Set(out)).slice(0, 20);
}
"""


# ----------------------------------------------------------------------------- helpers

_YES = {"yes", "y", "true", "1", "checked", "agree", "i agree", "accept"}
_NO = {"no", "n", "false", "0"}


def match_option(value: Any, options: list[str]) -> str | None:
    """Resolve a verified answer to exactly one visible option. Returns None if ambiguous/no match."""
    if value is None or not options:
        return None
    v = str(value).strip().lower()
    if not v:
        return None
    opts = [(o, o.strip().lower()) for o in options if o and o.strip()]
    exact = [o for o, ol in opts if ol == v]
    if len(exact) == 1:
        return exact[0]
    if v in _YES or v in _NO:
        want = "yes" if v in _YES else "no"
        hits = [o for o, ol in opts if re.match(rf"^{want}\b", ol)]
        return hits[0] if len(hits) == 1 else None
    starts = [o for o, ol in opts if ol.startswith(v) or v.startswith(ol)]
    if len(starts) == 1:
        return starts[0]
    contains = [o for o, ol in opts if v in ol or (len(ol) > 3 and ol in v)]
    if len(contains) == 1:
        return contains[0]
    num = re.search(r"\d+", v)
    if num:
        hits = [o for o, ol in opts if re.search(rf"\b{num.group(0)}\b", ol)]
        if len(hits) == 1:
            return hits[0]
    return None


def ensure_cover_letter_pdf(resume: GeneratedResume | None) -> str | None:
    """Renders the tailored cover letter (already factually grounded) to PDF for upload fields."""
    if not resume or not resume.cover_letter_text:
        return None
    out = Path(RESUMES_DIR) / f"{resume.id}_cover_letter.pdf"
    if out.exists():
        return str(out)
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

    styles = getSampleStyleSheet()
    story = []
    for para in resume.cover_letter_text.split("\n\n"):
        safe = para.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")
        story.extend([Paragraph(safe, styles["BodyText"]), Spacer(1, 8)])
    SimpleDocTemplate(str(out), pagesize=LETTER).build(story)
    return str(out)


@dataclass
class StepResult:
    mapped: list[dict[str, Any]]
    unanswered: list[dict[str, Any]]
    fill_errors: list[str]


# ----------------------------------------------------------------------------- agent

class ApplicationAgent:
    def __init__(
        self,
        application_id: str,
        job: JobPosting,
        profile: MasterProfile,
        resume: GeneratedResume | None,
        user_overrides: dict[str, str] | None = None,
        headless: bool = True,
    ):
        self.application_id = application_id
        self.job = job
        self.profile = profile
        self.resume = resume
        self.overrides = user_overrides or {}
        self.headless = headless
        self.log: list[dict[str, Any]] = []

    # -- logging
    def _log(self, event: str, **data: Any) -> None:
        entry = {"event": event, **data}
        self.log.append(entry)
        logger.info("app=%s %s %s", self.application_id[:8], event, data)

    def _shot(self, suffix: str) -> str:
        return str(SCREENSHOTS_DIR / f"{self.application_id}_{suffix}.png")

    def _result(self, outcome: str, reason: str, mapped=None, unanswered=None, screenshot=None, **extra) -> dict[str, Any]:
        payload = extra.pop("confirmation_payload", {}) or {}
        payload["agent_log"] = self.log[-40:]
        return {
            "outcome": outcome,
            "reason": reason,
            "mapped_fields": mapped or [],
            "unanswered_questions": unanswered or [],
            "screenshot_path": screenshot,
            "confirmation_payload": payload,
            **extra,
        }

    # -- page probes
    async def _human_verification(self, page) -> str | None:
        for sel in VISIBLE_CHALLENGE_SELECTORS:
            loc = page.locator(sel)
            try:
                n = await loc.count()
                for i in range(min(n, 3)):
                    if await loc.nth(i).is_visible():
                        return f"Human verification element detected ({sel})."
            except Exception:
                continue
        try:
            body = await page.inner_text("body", timeout=3000)
        except Exception:
            body = ""
        m = HUMAN_VERIFICATION_TEXT.search(body)
        return f"Human verification requested on page (\"{m.group(0)}\")." if m else None

    async def _extract(self, page, adapter: PortalAdapter) -> tuple[list[FormField], bool]:
        data = await page.evaluate(EXTRACT_FIELDS_JS, list(adapter.form_root_selectors))
        fields = [
            FormField(
                key=f["key"], name=f["name"], label=f["label"], type=f["type"], required=bool(f["required"]),
                options=f.get("options") or [], multi=bool(f.get("multi")),
            )
            for f in data["fields"]
        ]
        return fields, bool(data["hasPassword"])

    async def _find_apply_entry(self, page) -> bool:
        """On a job description page without a form, follow the 'Apply' link/button once."""
        for loc in (page.get_by_role("link", name=APPLY_ENTRY_TEXT), page.get_by_role("button", name=APPLY_ENTRY_TEXT)):
            try:
                if await loc.count() == 0:
                    continue
                target = loc.first
                href = await target.get_attribute("href")
                if href and not href.startswith(("javascript:", "#", "mailto:")):
                    await page.goto(await page.evaluate("(h) => new URL(h, location.href).href", href), wait_until="domcontentloaded", timeout=20000)
                else:
                    await target.click()
                    await page.wait_for_load_state("domcontentloaded", timeout=10000)
                await page.wait_for_timeout(800)
                self._log("followed_apply_entry", url=page.url)
                return True
            except Exception as exc:
                self._log("apply_entry_failed", error=str(exc)[:200])
        return False

    # -- mapping
    def _map(self, fields: list[FormField]) -> StepResult:
        questions = [f.as_question() for f in fields]
        mapped, unanswered = map_application_questions(
            questions, self.profile, self.job, resume=self.resume, user_overrides=self.overrides
        )
        by_name = {f.name: f for f in fields}
        final_mapped: list[dict[str, Any]] = []
        final_unanswered: list[dict[str, Any]] = []
        for m in mapped:
            f = by_name.get(m["field_name"])
            if f is None:
                continue
            m = {**m, "key": f.key, "options": f.options}
            override = self.overrides.get(f.name)

            # Cover letter upload fields get the cover letter, never the resume
            if f.type == "file" and re.search(r"cover\s*letter", f.label, re.I):
                path = ensure_cover_letter_pdf(self.resume)
                m.update(canonical_key="cover_letter_file", value=path, source="tailored_cover_letter" if path else None,
                         status="MAPPED" if path else ("NEEDS_USER_INPUT" if f.required else "OPTIONAL_MISSING"))

            # Consent / legal declarations: only with the user's explicit answer
            if f.type == "checkbox" and not f.multi and CONSENT_LABEL.search(f.label or ""):
                if override is not None and str(override).strip().lower() in _YES:
                    m.update(value="checked", source="user_override", status="MAPPED", canonical_key="consent")
                else:
                    m.update(value=None, source=None, status="NEEDS_USER_INPUT", canonical_key="consent",
                             reason="Legal declaration / consent requires your explicit confirmation; the agent never accepts it for you.")

            # Choice fields: the verified answer must resolve to exactly one visible option
            if m["status"] == "MAPPED" and f.type in ("select", "radio") and f.options:
                chosen = match_option(m["value"], f.options)
                if chosen is None:
                    m.update(status="NEEDS_USER_INPUT" if f.required else "OPTIONAL_MISSING",
                             reason=f"Verified answer '{m['value']}' does not match exactly one option {f.options[:8]}.", value=None)
                else:
                    m["value"] = chosen
            if m["status"] == "MAPPED" and f.type == "checkbox" and f.multi:
                m.update(status="NEEDS_USER_INPUT" if f.required else "OPTIONAL_MISSING",
                         reason="Multi-choice question needs your selection.", value=None)
            if m["status"] == "MAPPED" and f.type == "checkbox" and not f.multi and m.get("canonical_key") != "consent":
                if str(m["value"]).strip().lower() not in _YES | _NO:
                    m.update(status="NEEDS_USER_INPUT" if f.required else "OPTIONAL_MISSING",
                             reason="Checkbox needs an explicit yes/no answer.", value=None)
            if m["status"] == "MAPPED" and f.type == "file" and (not m["value"] or not os.path.exists(str(m["value"]))):
                m.update(status="NEEDS_USER_INPUT" if f.required else "OPTIONAL_MISSING",
                         reason="No generated file available for this upload.", value=None)

            final_mapped.append(m)
            if m["status"] == "NEEDS_USER_INPUT":
                final_unanswered.append(m)
        return StepResult(final_mapped, final_unanswered, [])

    # -- filling
    async def _fill(self, page, fields: list[FormField], step: StepResult) -> list[str]:
        errors: list[str] = []
        by_key = {f.key: f for f in fields}
        for m in step.mapped:
            if m["status"] != "MAPPED" or m.get("value") in (None, ""):
                continue
            f = by_key[m["key"]]
            val = str(m["value"])
            loc = page.locator(f'[data-karyntra-field="{f.key}"]').first
            try:
                if f.type == "file":
                    await loc.set_input_files(val)
                elif f.type == "select":
                    await loc.select_option(label=val)
                elif f.type == "radio":
                    await self._click_choice(page, f, val)
                elif f.type == "checkbox":
                    if val.strip().lower() in _YES:
                        await loc.check(force=True)
                    else:
                        await loc.uncheck(force=True)
                elif f.type == "combobox":
                    await self._fill_combobox(page, loc, val)
                elif f.type == "number":
                    step_attr = (await loc.get_attribute("step") or "1").strip().lower()
                    num = float(re.sub(r"[^0-9.\-]", "", val) or "nan")
                    if step_attr != "any":
                        step_v = float(step_attr) if step_attr else 1.0
                        # Floor to the field's granularity: never overstate (6.9 years → 6).
                        num = (num // step_v) * step_v
                    val = str(int(num)) if float(num).is_integer() else str(num)
                    m["value"] = val
                    await loc.fill(val)
                    await loc.dispatch_event("blur")
                else:
                    await loc.fill(val)
                    # React-controlled inputs: make sure blur/change handlers run
                    await loc.dispatch_event("blur")
            except Exception as exc:
                msg = f"Could not fill '{f.label}': {exc.__class__.__name__}: {str(exc).splitlines()[0][:160]}"
                errors.append(msg)
                m.update(status="NEEDS_USER_INPUT" if f.required else "OPTIONAL_MISSING", reason=msg)
                if f.required:
                    step.unanswered.append(m)
        return errors

    async def _click_choice(self, page, f: FormField, label: str) -> None:
        group = page.locator(f'input[type="{f.type}"][name="{f.name}"]') if f.name != f.key else page.locator(f'[data-karyntra-field="{f.key}"]')
        n = await group.count()
        for i in range(n):
            el = group.nth(i)
            el_label = await el.evaluate(
                "(e) => { let t=''; if (e.id) { const l=document.querySelector('label[for=\"'+CSS.escape(e.id)+'\"]'); if (l) t=l.innerText; }"
                " if (!t && e.closest('label')) t=e.closest('label').innerText; return (t || e.value || '').trim(); }"
            )
            if el_label.strip().lower() == label.strip().lower():
                await el.check(force=True)
                return
        raise ValueError(f"option '{label}' not found")

    async def _fill_combobox(self, page, loc, value: str) -> None:
        await loc.click()
        try:
            await loc.fill(value)
        except Exception:
            await page.keyboard.type(value, delay=20)
        option = page.get_by_role("option", name=re.compile(rf"^\s*{re.escape(value)}", re.I))
        try:
            await option.first.wait_for(state="visible", timeout=3500)
        except Exception:
            raise ValueError(f"No dropdown option matching '{value}' appeared")
        if await option.count() != 1:
            exact = page.get_by_role("option", name=re.compile(rf"^\s*{re.escape(value)}\s*$", re.I))
            if await exact.count() == 1:
                option = exact
            else:
                raise ValueError(f"Ambiguous dropdown options for '{value}'")
        await option.first.click()

    async def _visible_errors(self, page) -> list[str]:
        try:
            return await page.evaluate(VISIBLE_ERRORS_JS)
        except Exception:
            return []

    async def _find_button(self, page, adapter: PortalAdapter, kind: str):
        selectors = adapter.submit_selectors if kind == "submit" else adapter.next_selectors
        for sel in selectors:
            loc = page.locator(sel)
            try:
                if await loc.count() and await loc.first.is_visible():
                    text = (await loc.first.inner_text() if await loc.first.evaluate("e => e.tagName") != "INPUT" else await loc.first.get_attribute("value")) or ""
                    if kind == "submit" and NEXT_TEXT.search(text):
                        continue  # a generic submit button that actually advances a step
                    return loc.first
            except Exception:
                continue
        pattern = SUBMIT_TEXT if kind == "submit" else NEXT_TEXT
        for role in ("button", "link"):
            loc = page.get_by_role(role, name=pattern)
            try:
                if await loc.count() and await loc.first.is_visible():
                    return loc.first
            except Exception:
                continue
        if kind == "next":
            # A submit-type button labelled "Next"/"Continue"
            loc = page.locator("button[type='submit'], input[type='submit']")
            for i in range(await loc.count()):
                b = loc.nth(i)
                t = (await b.inner_text() if await b.evaluate("e => e.tagName") != "INPUT" else await b.get_attribute("value")) or ""
                if NEXT_TEXT.search(t) and await b.is_visible():
                    return b
        return None

    async def _verify_submission(self, page, adapter: PortalAdapter, pre_text: str, pre_url: str) -> dict[str, Any]:
        for _ in range(CONFIRM_WAIT_S):
            await page.wait_for_timeout(1000)
            hv = await self._human_verification(page)
            if hv:
                return {"outcome": "PAUSED_CAPTCHA", "reason": f"{hv} Appeared after submit; complete it manually."}
            url = page.url
            try:
                body = await page.inner_text("body", timeout=3000)
            except Exception:
                body = ""
            evidence: list[str] = []
            if adapter.is_confirmation_url(url) and url != pre_url:
                evidence.append(f"Confirmation URL: {url}")
            m = SUCCESS_TEXT.search(body)
            if m and not SUCCESS_TEXT.search(pre_text):
                evidence.append(f"Success message: \"{m.group(0)}\"")
            for phrase in adapter.extra_success_text:
                if phrase.lower() in body.lower() and phrase.lower() not in pre_text.lower():
                    evidence.append(f"Provider success text: \"{phrase}\"")
            conf = CONFIRMATION_ID.search(body)
            conf_id = conf.group(1) if conf and not CONFIRMATION_ID.search(pre_text) else None
            if evidence or conf_id:
                return {
                    "outcome": "SUBMITTED",
                    "confirmation_id": conf_id,
                    "evidence": evidence + ([f"Confirmation ID on page: {conf_id}"] if conf_id else []),
                    "final_url": url,
                    "excerpt": body[:600],
                }
            errs = await self._visible_errors(page)
            if errs and url == pre_url:
                return {"outcome": "FAILED", "reason": "Portal rejected the submission: " + " | ".join(errs[:5]), "errors": errs}
        return {
            "outcome": "SUBMISSION_UNCONFIRMED",
            "reason": "Submit was clicked but the portal showed no confirmation message, confirmation URL or reference number. "
                      "Check your email or the portal before treating this as submitted.",
            "final_url": page.url,
        }

    # -- main entry
    async def run(self, url: str, submit: bool) -> dict[str, Any]:
        from playwright.async_api import async_playwright

        adapter = select_adapter(url)
        target = adapter.prepare_url(url)
        self._log("start", adapter=adapter.name, url=target, submit=submit)
        all_mapped: list[dict[str, Any]] = []

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=self.headless)
            context = await browser.new_context(viewport={"width": 1280, "height": 900})
            page = await context.new_page()
            try:
                await page.goto(target, wait_until="domcontentloaded", timeout=25000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=6000)
                except Exception:
                    pass

                followed_entry = False
                for step_no in range(1, MAX_STEPS + 1):
                    hv = await self._human_verification(page)
                    if hv:
                        shot = self._shot("preview")
                        await page.screenshot(path=shot, full_page=True)
                        self._log("human_verification", step=step_no, detail=hv)
                        return self._result("PAUSED_CAPTCHA", f"{hv} Paused for manual completion.", all_mapped, [], shot)

                    fields, has_password = await self._extract(page, adapter)
                    self._log("extracted", step=step_no, url=page.url, fields=len(fields))
                    if has_password:
                        shot = self._shot("preview")
                        await page.screenshot(path=shot, full_page=True)
                        return self._result(
                            "NEEDS_USER_INPUT",
                            "This portal requires signing in or creating an account. Karyntra never enters passwords or creates accounts; "
                            "sign in and apply manually, or upload the tailored resume from the Resumes page.",
                            all_mapped, [], shot,
                        )
                    if not fields:
                        if not followed_entry and step_no == 1 and await self._find_apply_entry(page):
                            followed_entry = True
                            continue
                        shot = self._shot("preview")
                        await page.screenshot(path=shot, full_page=True)
                        return self._result(
                            "NEEDS_USER_INPUT",
                            "No fillable application form found at the target URL (it may require sign-in, open in a new window, or use an unsupported widget).",
                            all_mapped, [], shot,
                        )

                    step = self._map(fields)
                    fill_errors = await self._fill(page, fields, step)
                    all_mapped.extend(step.mapped)
                    self._log("filled", step=step_no, mapped=sum(1 for m in step.mapped if m["status"] == "MAPPED"),
                              unanswered=len(step.unanswered), fill_errors=fill_errors[:5])
                    shot = self._shot("preview")
                    await page.screenshot(path=shot, full_page=True)

                    if step.unanswered:
                        return self._result(
                            "NEEDS_USER_INPUT",
                            f"{len(step.unanswered)} required/sensitive question(s) on step {step_no} need your verified input before submission.",
                            all_mapped, step.unanswered, shot,
                        )

                    invalid = await page.evaluate(
                        "(keys) => keys.map(k => document.querySelector('[data-karyntra-field=\"' + k + '\"]'))"
                        ".filter(el => el && el.willValidate && !el.checkValidity())"
                        ".map(el => (el.getAttribute('name') || el.id) + ': ' + el.validationMessage)",
                        [m["key"] for m in step.mapped if m["status"] == "MAPPED"],
                    )
                    if invalid:
                        self._log("validation_failed", step=step_no, invalid=invalid[:5])
                        return self._result(
                            "NEEDS_USER_INPUT",
                            "Some filled answers do not meet the form's validation rules: " + " | ".join(invalid[:5]),
                            all_mapped, [], shot,
                        )

                    next_btn = await self._find_button(page, adapter, "next")
                    submit_btn = await self._find_button(page, adapter, "submit")
                    if next_btn is not None and submit_btn is None:
                        before = page.url
                        await next_btn.click()
                        try:
                            await page.wait_for_load_state("domcontentloaded", timeout=10000)
                        except Exception:
                            pass
                        await page.wait_for_timeout(800)
                        errs = await self._visible_errors(page)
                        new_fields, _ = await self._extract(page, adapter)
                        if errs and page.url == before and {f.label for f in new_fields} == {f.label for f in fields}:
                            return self._result("NEEDS_USER_INPUT", "The portal did not accept this step: " + " | ".join(errs[:5]),
                                                all_mapped, [], shot)
                        self._log("advanced", step=step_no, url=page.url)
                        continue

                    if submit_btn is None:
                        return self._result("FAILED", "Could not locate a Next or Submit button on the application form.", all_mapped, [], shot)

                    if not submit:
                        return self._result("PENDING_REVIEW", "Application form filled and validated. Ready for your review & approval.",
                                            all_mapped, [], shot)

                    pre_text = ""
                    try:
                        pre_text = await page.inner_text("body", timeout=3000)
                    except Exception:
                        pass
                    pre_url = page.url
                    self._log("submitting", step=step_no)
                    await submit_btn.click()
                    try:
                        await page.wait_for_load_state("domcontentloaded", timeout=15000)
                    except Exception:
                        pass
                    verdict = await self._verify_submission(page, adapter, pre_text, pre_url)
                    confirm_shot = self._shot("confirm")
                    await page.screenshot(path=confirm_shot, full_page=True)
                    self._log("verified", outcome=verdict["outcome"], evidence=verdict.get("evidence"))
                    if verdict["outcome"] == "SUBMITTED":
                        return self._result(
                            "SUBMITTED",
                            "Submission confirmed by the portal.",
                            all_mapped, [], confirm_shot,
                            confirmation_id=verdict.get("confirmation_id"),
                            confirmation_payload={
                                "final_url": verdict.get("final_url"),
                                "evidence": verdict.get("evidence"),
                                "confirmation_excerpt": verdict.get("excerpt"),
                                "adapter": adapter.name,
                            },
                        )
                    return self._result(verdict["outcome"], verdict["reason"], all_mapped, [], confirm_shot,
                                        confirmation_payload={"final_url": verdict.get("final_url"), "adapter": adapter.name,
                                                              "errors": verdict.get("errors")})

                return self._result("NEEDS_USER_INPUT", f"Application has more than {MAX_STEPS} steps; finish it manually.", all_mapped, [],
                                    self._shot("preview"))
            finally:
                await context.close()
                await browser.close()
