"""Bacarıq adlarını vahid formaya salır: 'Microsoft Excel' və 'Excel' eyni bacarıqdır."""

# açar: kiçik hərflərlə yazılış, qiymət: vahid ad
ALIASES = {
    "microsoft excel": "Excel",
    "ms excel": "Excel",
    "excel": "Excel",
    "microsoft power bi": "Power BI",
    "powerbi": "Power BI",
    "power bi": "Power BI",
    "postgres": "PostgreSQL",
    "postgresql": "PostgreSQL",
    "microsoft sql server": "SQL Server",
    "ms sql": "SQL Server",
    "mssql": "SQL Server",
    "sql server": "SQL Server",
    "js": "JavaScript",
    "javascript": "JavaScript",
    "ts": "TypeScript",
    "typescript": "TypeScript",
    "node": "Node.js",
    "nodejs": "Node.js",
    "node.js": "Node.js",
    "sklearn": "scikit-learn",
    "scikit learn": "scikit-learn",
    "scikit-learn": "scikit-learn",
    "golang": "Go",
    "k8s": "Kubernetes",
    "gcp": "Google Cloud",
    "google cloud platform": "Google Cloud",
    "amazon web services": "AWS",
}


def normalize_skill(skill: str) -> str:
    key = " ".join(skill.lower().split())
    if key in ALIASES:
        return ALIASES[key]
    if key.startswith("microsoft "):  # 'Microsoft Word' -> 'Word'
        return skill.strip()[len("microsoft "):].strip()
    return " ".join(skill.split())


def normalize_skills(skills: list[str]) -> list[str]:
    """Hər bacarığı vahid formaya salır və təkrarları atır (sıra qorunur)."""
    seen: set[str] = set()
    result: list[str] = []
    for skill in skills:
        name = normalize_skill(skill)
        if name and name.lower() not in seen:
            seen.add(name.lower())
            result.append(name)
    return result
