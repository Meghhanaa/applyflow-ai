from __future__ import annotations

import re

# Canonical skill map: canonical_name -> (category, [aliases])
SKILL_TAXONOMY: dict[str, tuple[str, list[str]]] = {
    # Languages
    "Python": ("Programming Language", ["python", "py", "python3"]),
    "TypeScript": ("Programming Language", ["typescript", "ts"]),
    "JavaScript": ("Programming Language", ["javascript", "js", "es6", "ecmascript"]),
    "Java": ("Programming Language", ["java", "java 17", "java 11", "jdk"]),
    "Go": ("Programming Language", ["golang", "go lang"]),
    "Rust": ("Programming Language", ["rust", "rustlang"]),
    "C++": ("Programming Language", ["c++", "cpp"]),
    "C#": ("Programming Language", ["c#", "csharp", ".net"]),
    "SQL": ("Programming Language", ["sql", "t-sql", "pl/sql"]),
    "Scala": ("Programming Language", ["scala"]),
    "R": ("Programming Language", ["r programming", "rstudio"]),
    "Bash": ("Programming Language", ["bash", "shell scripting", "zsh"]),
    # Backend & Web Frameworks
    "FastAPI": ("Framework", ["fastapi"]),
    "Django": ("Framework", ["django", "drf", "django rest framework"]),
    "Flask": ("Framework", ["flask"]),
    "Node.js": ("Framework", ["node.js", "nodejs", "node"]),
    "Express.js": ("Framework", ["express.js", "expressjs", "express"]),
    "NestJS": ("Framework", ["nestjs", "nest.js"]),
    "Spring Boot": ("Framework", ["spring boot", "springboot", "spring"]),
    "React": ("Framework", ["react", "reactjs", "react.js"]),
    "Next.js": ("Framework", ["next.js", "nextjs"]),
    "Vue.js": ("Framework", ["vue.js", "vuejs", "vue"]),
    "Angular": ("Framework", ["angular"]),
    "Tailwind CSS": ("Framework", ["tailwind", "tailwindcss", "tailwind css"]),
    "GraphQL": ("API", ["graphql", "apollo"]),
    "REST API": ("API", ["rest api", "restful", "rest apis", "openapi", "swagger"]),
    "gRPC": ("API", ["grpc", "protobuf"]),
    # Databases & Storage
    "PostgreSQL": ("Database", ["postgresql", "postgres", "psql"]),
    "MySQL": ("Database", ["mysql", "mariadb"]),
    "MongoDB": ("Database", ["mongodb", "mongo"]),
    "Redis": ("Database", ["redis"]),
    "Elasticsearch": ("Database", ["elasticsearch", "opensearch"]),
    "SQLite": ("Database", ["sqlite"]),
    "Snowflake": ("Database", ["snowflake"]),
    "BigQuery": ("Database", ["bigquery", "google bigquery"]),
    "DynamoDB": ("Database", ["dynamodb"]),
    "Cassandra": ("Database", ["cassandra"]),
    # Cloud & DevOps
    "AWS": ("Cloud & DevOps", ["aws", "amazon web services", "ec2", "s3", "lambda", "ecs", "eks"]),
    "GCP": ("Cloud & DevOps", ["gcp", "google cloud", "google cloud platform"]),
    "Azure": ("Cloud & DevOps", ["azure", "microsoft azure"]),
    "Docker": ("Cloud & DevOps", ["docker", "dockerfile", "docker-compose"]),
    "Kubernetes": ("Cloud & DevOps", ["kubernetes", "k8s", "helm"]),
    "Terraform": ("Cloud & DevOps", ["terraform", "iac"]),
    "CI/CD": ("Cloud & DevOps", ["ci/cd", "github actions", "gitlab ci", "jenkins", "circleci"]),
    "Linux": ("Cloud & DevOps", ["linux", "ubuntu"]),
    "Git": ("Tools", ["git", "github", "gitlab", "bitbucket"]),
    "Nginx": ("Cloud & DevOps", ["nginx"]),
    # Data Engineering & Analytics
    "Apache Spark": ("Data Engineering", ["spark", "pyspark", "apache spark"]),
    "Apache Kafka": ("Data Engineering", ["kafka", "apache kafka"]),
    "Apache Airflow": ("Data Engineering", ["airflow", "apache airflow"]),
    "dbt": ("Data Engineering", ["dbt", "data build tool"]),
    "Pandas": ("Data & ML", ["pandas"]),
    "NumPy": ("Data & ML", ["numpy"]),
    "ETL": ("Data Engineering", ["etl", "elt", "data pipelines", "data pipeline"]),
    "Tableau": ("BI & Analytics", ["tableau"]),
    "Power BI": ("BI & Analytics", ["power bi", "powerbi"]),
    "Excel": ("BI & Analytics", ["excel", "microsoft excel"]),
    # AI / ML
    "PyTorch": ("AI/ML", ["pytorch"]),
    "TensorFlow": ("AI/ML", ["tensorflow", "keras"]),
    "Scikit-learn": ("AI/ML", ["scikit-learn", "sklearn"]),
    "LangChain": ("AI/ML", ["langchain", "langgraph"]),
    "LLM": ("AI/ML", ["llm", "large language models", "llms", "generative ai", "genai"]),
    "RAG": ("AI/ML", ["rag", "retrieval augmented generation"]),
    "Hugging Face": ("AI/ML", ["hugging face", "huggingface", "transformers"]),
    "OpenAI API": ("AI/ML", ["openai", "openai api"]),
    "NLP": ("AI/ML", ["nlp", "natural language processing"]),
    "Computer Vision": ("AI/ML", ["computer vision", "opencv"]),
    "Vector Databases": ("AI/ML", ["pinecone", "qdrant", "weaviate", "pgvector", "chroma"]),
    # Testing & Queueing
    "Playwright": ("Testing & Automation", ["playwright"]),
    "Selenium": ("Testing & Automation", ["selenium"]),
    "Pytest": ("Testing & Automation", ["pytest"]),
    "Jest": ("Testing & Automation", ["jest"]),
    "Celery": ("Backend Systems", ["celery"]),
    "RabbitMQ": ("Backend Systems", ["rabbitmq"]),
    "Microservices": ("Architecture", ["microservices", "distributed systems"]),
    "System Design": ("Architecture", ["system design"]),
    "Agile": ("Methodology", ["agile", "scrum", "jira"]),
}

# Precompile safe boundary regexes for skill extraction
_SKILL_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = []
for _canon, (_cat, _aliases) in SKILL_TAXONOMY.items():
    for _alias in [_canon.lower(), *_aliases]:
        escaped = re.escape(_alias)
        # Special handling for C++, C#, .NET
        if any(ch in _alias for ch in ("+", "#", ".")):
            pat = re.compile(rf"(?<!\w){escaped}(?!\w)", re.IGNORECASE)
        else:
            pat = re.compile(rf"\b{escaped}\b", re.IGNORECASE)
        _SKILL_PATTERNS.append((_canon, _cat, pat))


ALIAS_TO_CANONICAL: dict[str, str] = {}
for _canon, (_cat, _aliases) in SKILL_TAXONOMY.items():
    ALIAS_TO_CANONICAL[_canon.lower()] = _canon
    for _alias in _aliases:
        ALIAS_TO_CANONICAL[_alias.lower()] = _canon


def normalize_skill_name(name: str) -> str:
    cleaned = name.strip()
    return ALIAS_TO_CANONICAL.get(cleaned.lower(), cleaned)


def extract_skills_from_text(text: str) -> list[dict[str, str]]:
    if not text:
        return []
    found: dict[str, str] = {}
    for canon, cat, pat in _SKILL_PATTERNS:
        if canon not in found and pat.search(text):
            found[canon] = cat
    return [{"name": k, "category": v} for k, v in found.items()]


ROLE_TEMPLATES: dict[str, dict] = {
    "Software Development Engineer": {
        "keywords": ["software engineer", "sde", "software developer", "swe"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["Programming Language", "Framework", "Architecture", "Database", "Cloud & DevOps"],
    },
    "Python Developer": {
        "keywords": ["python developer", "python engineer", "django", "fastapi"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["Programming Language", "Framework", "Backend Systems", "Database", "Testing & Automation"],
    },
    "Backend Developer": {
        "keywords": ["backend", "back-end", "api engineer", "platform engineer", "distributed systems"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["Programming Language", "Framework", "API", "Database", "Backend Systems", "Cloud & DevOps"],
    },
    "Full Stack Developer": {
        "keywords": ["full stack", "fullstack", "full-stack", "frontend", "react", "next.js"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["Framework", "Programming Language", "API", "Database", "Cloud & DevOps"],
    },
    "AI/ML Engineer": {
        "keywords": ["ai engineer", "ml engineer", "machine learning", "llm", "genai", "deep learning", "nlp", "data scientist"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["AI/ML", "Programming Language", "Data & ML", "Cloud & DevOps"],
    },
    "Data Engineer": {
        "keywords": ["data engineer", "etl", "spark", "kafka", "airflow", "data pipeline", "dbt", "snowflake"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["Data Engineering", "Database", "Programming Language", "Cloud & DevOps"],
    },
    "Data Analyst": {
        "keywords": ["data analyst", "analytics engineer", "bi analyst", "tableau", "power bi"],
        "section_order": ["summary", "skills", "experience", "projects", "education", "certifications"],
        "focus_categories": ["BI & Analytics", "Database", "Data & ML", "Programming Language"],
    },
    "Business Analyst": {
        "keywords": ["business analyst", "product analyst", "operations analyst", "ba "],
        "section_order": ["summary", "experience", "skills", "projects", "education", "certifications"],
        "focus_categories": ["BI & Analytics", "Methodology", "Database"],
    },
}


def classify_role_template(title: str, jd_text: str = "") -> str:
    combined = f"{title} {jd_text[:800]}".lower()
    best_role = "Software Development Engineer"
    best_hits = 0
    for role, cfg in ROLE_TEMPLATES.items():
        hits = sum(1 for kw in cfg["keywords"] if kw in combined)
        # Prioritize title matches strongly
        title_hits = sum(2 for kw in cfg["keywords"] if kw in title.lower())
        total = hits + title_hits
        if total > best_hits:
            best_hits = total
            best_role = role
    return best_role

