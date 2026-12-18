from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

root = Path(__file__).resolve().parents[1]
archive = root.parent / "NimbusDesk-review.zip"
with ZipFile(archive, "w", ZIP_DEFLATED) as out:
    for pattern in ("*.py", "*.sql", "config.json", "*.yaml", "Dockerfile", "requirements.*",
                    "README.md", "*.sh", "Start.cmd", ".dockerignore", ".gitignore",
                    "linux/*.py", "experiments/*.py", "experiments/*.sh", "experiments/*.yaml",
                    "experiments/*.md", "reports/experiment/*.json*",
                    "reports/experiment-gpu/*.jsonl", "reports/experiment-gpu/summary.json",
                    "reports/experiment-gpu/gpu-*.txt", "data/*.json*", "reports/*.md", "reports/local-*.txt", "reports/local-demo.json", "reports/before-demo.json", "reports/pre-rag-demo.json"):
        for path in sorted(root.glob(pattern)):
            out.write(path, path.relative_to(root.parent))
with ZipFile(archive) as check:
    if check.testzip():
        raise ValueError("Ошибка проверки ZIP")
print(archive)
