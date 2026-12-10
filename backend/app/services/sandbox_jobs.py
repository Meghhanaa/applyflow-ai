from __future__ import annotations

from typing import Any

# Realistic built-in Sandbox ATS job postings served by our local ATS verification portal
# Used for deterministic end-to-end testing of discovery, matching, resume generation,
# Playwright form filling, file upload, and CAPTCHA-pause handling.
SANDBOX_JOBS: list[dict[str, Any]] = [
    {
        "external_id": "sbx-python-backend-01",
        "company": "Veridian Cloud Systems (Sandbox ATS)",
        "title": "Senior Python & FastAPI Backend Engineer",
        "location": "Remote",
        "work_mode": "Remote",
        "salary_min": 135000,
        "salary_max": 165000,
        "salary_currency": "USD",
        "salary_text": "$135,000 - $165,000",
        "has_captcha": False,
        "description": (
            "We are hiring a Senior Python & FastAPI Backend Engineer to scale our distributed APIs and automation services.\n\n"
            "Requirements:\n"
            "• 2+ years of production experience building backend services in Python and FastAPI or Django.\n"
            "• Strong knowledge of PostgreSQL, SQL, Redis, and Docker.\n"
            "• Experience designing REST APIs, background job queues (Celery/async workers), and automated tests with Pytest.\n"
            "• Bachelor's degree in Computer Science or equivalent engineering experience.\n\n"
            "Nice to have:\n"
            "• Experience with AWS, Kubernetes, TypeScript, or LLM integrations."
        ),
        "questions": [
            {"name": "full_name", "label": "Full Name", "type": "text", "required": True},
            {"name": "email", "label": "Email Address", "type": "email", "required": True},
            {"name": "phone", "label": "Phone Number", "type": "tel", "required": True},
            {"name": "location", "label": "Current Location", "type": "text", "required": True},
            {"name": "linkedin_url", "label": "LinkedIn Profile URL", "type": "url", "required": True},
            {"name": "github_url", "label": "GitHub Profile URL", "type": "url", "required": False},
            {"name": "total_experience_years", "label": "Total Years of Work Experience", "type": "text", "required": True},
            {"name": "current_ctc", "label": "Current CTC / Salary", "type": "text", "required": True},
            {"name": "expected_ctc", "label": "Expected CTC / Salary", "type": "text", "required": True},
            {"name": "notice_period_days", "label": "Notice Period (in days)", "type": "text", "required": True},
            {"name": "work_authorization", "label": "Are you legally authorized to work in this region?", "type": "text", "required": True},
            {"name": "visa_sponsorship", "label": "Will you require visa sponsorship now or in the future?", "type": "text", "required": True},
            {"name": "resume_file", "label": "Upload Tailored Resume (PDF/DOCX)", "type": "file", "required": True},
            {"name": "cover_letter", "label": "Cover Letter", "type": "textarea", "required": False},
        ],
    },
    {
        "external_id": "sbx-aiml-02",
        "company": "NeuralForge Labs (Sandbox ATS)",
        "title": "AI / ML Platform Engineer (LLMs & RAG)",
        "location": "Bengaluru, India / Hybrid",
        "work_mode": "Hybrid",
        "salary_min": 2400000,
        "salary_max": 3600000,
        "salary_currency": "INR",
        "salary_text": "24 - 36 LPA",
        "has_captcha": False,
        "description": (
            "Join NeuralForge Labs to build production RAG pipelines, evaluation harnesses, and LLM agent workflows.\n\n"
            "Requirements:\n"
            "• 1+ years of experience in Python, LLM orchestration, RAG, and Vector Databases.\n"
            "• Hands-on experience with FastAPI, PostgreSQL, Docker, and OpenAI API or Hugging Face.\n"
            "• Strong software engineering fundamentals and Git workflow.\n\n"
            "Nice to have:\n"
            "• PyTorch, LangChain, Next.js, TypeScript, Playwright."
        ),
        "questions": [
            {"name": "full_name", "label": "Full Name", "type": "text", "required": True},
            {"name": "email", "label": "Email Address", "type": "email", "required": True},
            {"name": "phone", "label": "Phone Number", "type": "tel", "required": True},
            {"name": "current_company", "label": "Current Company", "type": "text", "required": False},
            {"name": "total_experience_years", "label": "Total Experience (Years)", "type": "text", "required": True},
            {"name": "expected_ctc", "label": "Expected Compensation", "type": "text", "required": True},
            {"name": "notice_period_days", "label": "Notice Period (Days)", "type": "text", "required": True},
            {"name": "willing_to_relocate", "label": "Are you willing to relocate?", "type": "text", "required": True},
            {"name": "resume_file", "label": "Resume Attachment", "type": "file", "required": True},
        ],
    },
    {
        "external_id": "sbx-fullstack-03",
        "company": "OrbitStack Commerce (Sandbox ATS)",
        "title": "Full Stack Engineer (Next.js + TypeScript + Python)",
        "location": "Remote",
        "work_mode": "Remote",
        "salary_min": 120000,
        "salary_max": 150000,
        "salary_currency": "USD",
        "salary_text": "$120,000 - $150,000",
        "has_captcha": True,  # Deliberately tests CAPTCHA detection & pause guardrail!
        "description": (
            "OrbitStack is seeking a Full Stack Engineer proficient in Next.js, React, TypeScript, Tailwind CSS, and Python/FastAPI.\n\n"
            "Requirements:\n"
            "• 2+ years building responsive web apps with React, Next.js, and TypeScript.\n"
            "• Backend API development using Python, FastAPI, or Node.js with PostgreSQL.\n"
            "• Experience with CI/CD, Docker, and automated end-to-end testing.\n\n"
            "Nice to have:\n"
            "• Redis, Playwright, AWS."
        ),
        "questions": [
            {"name": "full_name", "label": "Full Name", "type": "text", "required": True},
            {"name": "email", "label": "Email", "type": "email", "required": True},
            {"name": "phone", "label": "Phone", "type": "tel", "required": True},
            {"name": "linkedin_url", "label": "LinkedIn URL", "type": "url", "required": True},
            {"name": "resume_file", "label": "Resume (PDF/DOCX)", "type": "file", "required": True},
        ],
    },
]

