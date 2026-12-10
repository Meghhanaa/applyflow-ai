# Karyntra — AI Auto-Apply Job Platform

A full-stack, production-ready AI job application platform where you enter your verified Master Profile **once**, and the agent discovers relevant jobs, analyzes Job Descriptions, generates custom single-column ATS PDF & DOCX resumes per JD, maps application forms accurately, and executes applications across 3 automation modes.

## Key Capabilities
- **One-Time Master Profile & Resume Parsing**: Upload PDF/DOCX resumes (`pypdf` + `python-docx`), extract fields using AI or built-in deterministic NLP, verify/edit every field, maintain multiple profile versions, and flag missing fields without ever fabricating data.
- **Job Discovery & Smart Matching**: Live connectors for Remotive, Arbeitnow, Greenhouse Boards, Lever Postings, direct career URL import, manual JD import, and a built-in Local Verification ATS Sandbox (`/api/v1/sandbox/apply/{id}`). Deduplicates postings, flags expired/suspicious listings, and computes compatibility scores (`EXCELLENT_MATCH`, `GOOD_MATCH`, `POOR_MATCH`).
- **JD-Specific ATS Resume & Cover Letter Engine**: Generates separate tailored PDF (`reportlab`) & DOCX (`python-docx`) resumes per JD across 8+ role templates, with keyword coverage analysis and factual grounding audits.
- **Intelligent Form Mapping & Playwright Automation**: Maps form labels to verified profile fields, computed experience years, and encrypted Custom Q&A bank; pauses on sensitive/missing questions (`NEEDS_USER_INPUT`) or CAPTCHA/OTP walls (`PAUSED_CAPTCHA`).
- **3 Automation Modes & Resumable Worker**: Switch between `FULL_AUTO`, `REVIEW_BEFORE_APPLY`, and `DISCOVERY_ONLY` with a persistent DB-backed crash-resumable task queue.
- **Autonomous Career Agent (Phase 1)**: Agent Control Center (`/agent`) with pause/resume/stop, scheduled profile-driven discovery, monitored company boards (Greenhouse, Lever, Ashby, SmartRecruiters, Workable, RSS, career pages with JSON-LD), filters, fraud scoring, cross-platform dedupe, daily liveness checks, Universal Job URL Intelligence (`POST /api/v1/jobs/url-intelligence`), and a multi-step application agent that only reports `SUBMITTED` with real confirmation evidence (otherwise `SUBMISSION_UNCONFIRMED`). See [docs/CAREER_AGENT_ROADMAP.md](docs/CAREER_AGENT_ROADMAP.md) for the audit, feature matrix and remaining phases.
- **Security & Data Sovereignty**: Bcrypt password hashing, JWT + HTTP-only session cookies, Fernet (`AES-128-CBC + HMAC-SHA256`) field-level encryption for PII/salary/eligibility/API keys, audit logs, JSON data export, and full account deletion.

## Quick Start

### 1. Backend (FastAPI + SQLAlchemy + Playwright)
```bash
cd backend
.venv/bin/uvicorn app.main:app --reload --port 8000
```
*(Uses SQLite by default at `backend/data/applyflow.db`; set `DATABASE_URL=postgresql+psycopg://...` and start `docker compose up -d` for PostgreSQL + Redis.)*

### 2. Frontend (Next.js + React + TypeScript + Tailwind CSS)
```bash
cd frontend
npm run dev
```
Open `http://localhost:3000`.

### 3. Run End-to-End Verification Suite
```bash
PYTHONPATH=backend backend/.venv/bin/pytest backend/tests/test_end_to_end.py -v
```

