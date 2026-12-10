# Karyntra → Autonomous AI Career Agent: Audit, Feature Matrix & Architecture

_Audit date: 2026-12-10. Baseline: commit `5d67be2`._

## 1. Codebase audit summary

| Layer | Stack | Notes |
|---|---|---|
| API | FastAPI, 10 routers under `/api/v1` | Cookie/JWT auth, audit logging via `log_audit` |
| Persistence | SQLAlchemy 2, SQLite (WAL) default, Postgres optional | **No migration tool** — schema is created with `Base.metadata.create_all`, which never adds columns to existing tables |
| Background work | `ResumableAutomationWorker` (asyncio loop in the API process) polling `automation_tasks` | Checkpoint JSON, retries with exponential backoff, crash recovery of `RUNNING` tasks. No scheduler, no priorities, no idempotency keys, no per-user pause |
| Discovery | `job_connectors.py` (Remotive, Arbeitnow, Greenhouse, Lever + sandbox), `job_discovery.py` (ingest, dedupe, analyze, match) | Hard-coded `if/elif` dispatch; Greenhouse falls back to hard-coded `figma`/`discord` slugs |
| JD analysis | `jd_analyzer.py` — deterministic NLP + optional OpenAI/Gemini JSON | Fraud = 3 regexes; expiry = 4 text regexes, never re-checked |
| Matching | `job_matcher.py` — weighted score (skills 45 / exp 22 / role 13 / location 10 / edu 5 / salary 5) | Exact-string skill match only, 3 classes, ineligible jobs collapse into `POOR_MATCH` |
| Resume | `resume_generator.py` — reportlab PDF + python-docx, 8 role templates, factual audit (companies + skills) | ATS score = keyword overlap; no parse-back verification, no PDF/DOCX consistency check |
| Forms | `form_intelligence.py` — 30 canonical regex patterns + encrypted custom Q&A bank | Never guesses sensitive answers (good) |
| Browser | `playwright_applicator.py` — single-page `form input/textarea/select` fill | No radios/checkboxes, no multi-step, no custom dropdowns, no adapters |
| Frontend | Next.js 14 + Tailwind, 11 pages | Shell + pages for jobs, resumes, applications, automation, settings |
| Tests | 1 end-to-end test (live uvicorn + Playwright against sandbox portal) | Ran against the developer DB with `drop_all` — fixed by `tests/conftest.py` |

### Defects found during the audit

1. **Fabricated submission confirmation (critical, violates rule 10).** `playwright_applicator.py` returned `outcome="SUBMITTED"` after any submit click, inventing `PW-<id>` when no confirmation text was found — even if the page showed a validation error.
2. **Test suite wiped the dev database** (`drop_all` on the configured engine). Fixed.
3. Greenhouse discovery silently searched `figma`/`discord` when no target companies were configured.
4. `fetch_job_from_url` guessed company from page `<title>`; ignored structured `JobPosting` JSON-LD that most career sites publish.
5. Expiry was only detected at ingest; postings were never re-checked.
6. No schema migration path: any new column on an existing table would silently not exist on an existing SQLite DB.

## 2. Existing vs required feature matrix

Legend: ✅ exists & works · 🟡 partial / placeholder · ❌ missing · 🚫 not permitted (ToS / no official API) — handled via URL import

### Module 1 — Universal Job Discovery
| Requirement | Before | After Phase 1 |
|---|---|---|
| Remotive, Arbeitnow, Greenhouse, Lever | ✅ | ✅ (moved behind connector registry) |
| Ashby | ❌ | ✅ public posting API |
| SmartRecruiters | ❌ | ✅ public postings API |
| Workable | ❌ | ✅ public widget API |
| RSS / Atom feeds | ❌ | ✅ generic feed connector |
| Company career pages | 🟡 one-off URL import | ✅ monitored sources + JSON-LD extraction |
| LinkedIn / Indeed / Naukri / Wellfound / Instahyre / Cutshort | 🚫 | 🚫 search; ✅ URL intelligence recognizes them and extracts JSON-LD where the page serves it publicly |
| Scheduled discovery | ❌ | ✅ per-user interval scheduler |
| Query generation from master profile | 🟡 preferred roles or headline | ✅ roles + headline + top verified skills |
| Location / remote / salary / experience filters | ❌ | ✅ `DiscoveryFilters` |
| Expiration detection | 🟡 ingest-time text only | ✅ `validThrough` + periodic liveness re-check |
| Fraud detection | 🟡 3 regexes | ✅ scored multi-signal detector |
| Cross-platform dedupe | 🟡 company+title+location hash | ✅ normalized company/title + description similarity across sources |
| Universal Job URL Intelligence | 🟡 | ✅ provider detection (20+ ATS/boards), structured API → JSON-LD → HTML → optional rendered fallback, apply-endpoint resolution |

### Module 4 — Universal Application Automation
| Requirement | Before | After Phase 1 |
|---|---|---|
| Single-page forms | ✅ | ✅ |
| Radios, checkboxes, custom/searchable selects | ❌ | ✅ |
| Multi-step navigation | ❌ | ✅ (bounded step loop) |
| Portal adapter architecture | ❌ | ✅ `PortalAdapter` base + Greenhouse, Lever, Ashby, Generic, Sandbox |
| Confirmation recognition | 🟡 (fabricated) | ✅ evidence-based; `SUBMISSION_UNCONFIRMED` when evidence is missing |
| CAPTCHA / OTP pause | ✅ | ✅ (extended signals; re-checked after every step) |
| Answer intelligence (reuse verified answers) | 🟡 | 🟡 unchanged — Phase 2 |

### Modules 2, 3, 5–10
| Module | State | Planned phase |
|---|---|---|
| 2 Advanced matching (semantic, explainable, 5 classes) | 🟡 weighted exact-match | Phase 2 |
| 3 Resume intelligence (ATS parse simulation, PDF/DOCX consistency, versions, bullet diff) | ✅ `resume_intelligence.py`: parse-back of PDF+DOCX, structured parse, consistency, keyword coverage on extracted text, section/layout checks, per-bullet diff, full factual audit incl. AI-summary rejection, version compare; UI panel on ATS Resumes | Done (Phase 1) |
| 5 Recruiter discovery & outreach | ❌ | Phase 3 — public info only, user-approved sends, opt-out ledger |
| 6 Email intelligence (Gmail/Outlook official APIs) | ❌ (SMTP notifications only) | Phase 3 — needs OAuth client credentials from the user |
| 7 Interview coach (workspace, voice mock interviewer) | 🟡 one-shot prep pack | Phase 3 |
| 8 Career memory & analytics | 🟡 dashboard counters | Phase 3 |
| 9 Orchestrator (durable workflows) | 🟡 task queue w/ retries | Phase 1 adds scheduler, priority, idempotency, pause; Phase 2 workflow graph |
| 10 Premium UI | 🟡 | Incremental per module |

## 3. Phase 1 integration architecture

```
            ┌───────────────────── Scheduler (worker tick) ─────────────────────┐
            │ per user: AutomationConfig.discovery_interval_minutes, paused flag │
            └──────────────┬─────────────────────────────────────────────────────┘
                           ▼ enqueue DISCOVER (idempotency key = user+window)
 ┌──────────────── ConnectorRegistry ────────────────┐      ┌──── JobUrlIntelligence ────┐
 │ remotive · arbeitnow · greenhouse · lever · ashby │      │ detect provider → API /     │
 │ smartrecruiters · workable · rss · career_page    │      │ JSON-LD / HTML / rendered   │
 └──────────────┬────────────────────────────────────┘      └─────────────┬──────────────┘
                ▼ RawDiscoveredJob                                         ▼
        DiscoveryFilters ─▶ FraudDetector ─▶ CrossPlatformDeduper ─▶ ingest_raw_job (existing)
                                                                           ▼
                                                       JobMatch (existing) ─▶ PROCESS_JOB task
                                                                           ▼
                                  application_engine (existing) ─▶ PortalAdapter.select(url)
                                     Greenhouse | Lever | Ashby | Sandbox | Generic
                                     detect → extract schema → map (form_intelligence) →
                                     fill → validate → next step … → submit → verify evidence
```

Design rules applied:
- **Extend, don't replace.** Existing function names (`fetch_job_from_url`, `run_job_discovery`, `inspect_and_fill_application_form`) keep their signatures; they now delegate to the new services.
- **Additive schema only.** New tables via `create_all`; new columns on existing tables via `app/db/migrations.py` (idempotent `ALTER TABLE … ADD COLUMN`), so existing rows are preserved.
- **Honest outcomes.** An application is `SUBMITTED` only with confirmation evidence (confirmation text pattern, a known ATS thank-you URL, or the provider's success marker). Otherwise `SUBMISSION_UNCONFIRMED`, with screenshot, for the user to verify.
- **Permitted access only.** Public, documented job-board APIs and publicly served pages. No login automation, no CAPTCHA solving, no scraping of LinkedIn/Indeed/Naukri search results.

## Module 3 — Resume Intelligence (done)

- Every generated resume is read back from its real PDF and DOCX files (pypdf / python-docx) and checked:
  text extraction (no junk characters), fact recovery under the right headings, role/company/date parsing,
  PDF/DOCX word-level consistency, keyword coverage on the extracted text, section structure, page length.
- Defects found by the read-back and fixed in `resume_generator.py`:
  - `•` in standard PDF fonts extracts as U+007F → bullets are now `-`.
  - `Title — Company | Location (dates)` parsed the location as the company → now `Title | Company | Location | Dates`.
  - "Certifications & Achievements" was not a recognised heading → parser pattern extended.
  - An external-LLM summary was never fact-checked → it is now audited and replaced by the grounded summary if it adds unsupported years, figures or skills.
- Per-bullet diff against the master profile: kept / modified (word diff, new figures flagged) / unsourced, reorders and omissions explained.
- No promised ATS score: `ats_score` is labelled a keyword-coverage estimate; checks are pass / warn / fail with evidence.
- API: `GET /resumes/{id}/intelligence` (built lazily for older resumes), `POST /resumes/{id}/analyze`, `GET /resumes/{id}/versions`, `GET /resumes/compare?older_id=&newer_id=`.
