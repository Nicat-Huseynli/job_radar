"""10 test vakansiyasını API-yə göndərir. Yalnız standart Python lazımdır.

İstifadə (is-radari qovluğunda, docker compose işləyərkən):
    python scripts/load_test_vacancies.py          # hamısı
    python scripts/load_test_vacancies.py 01       # yalnız adı 01 ilə başlayan fayl
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "http://localhost:8000/vacancies/extract"
FOLDER = Path(__file__).resolve().parent.parent / "test-data" / "vakansiyalar"


def read_vacancy(path: Path):
    """Faylın başındakı başlıqdan linki, '---'-dən sonrakı hissədən mətni ayırır."""
    head, _, body = path.read_text(encoding="utf-8").partition("\n---\n")
    url = next(
        (line.split(":", 1)[1].strip() for line in head.splitlines() if line.startswith("Mənbə:")),
        None,
    )
    return body.strip(), url


def main():
    prefix = sys.argv[1] if len(sys.argv) > 1 else ""
    files = sorted(FOLDER.glob(f"{prefix}*.txt"))
    for path in files:
        text, url = read_vacancy(path)
        payload = json.dumps({"text": text, "source_url": url}).encode("utf-8")
        request = urllib.request.Request(
            API, data=payload, headers={"Content-Type": "application/json"}
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as resp:
                result = json.load(resp)
            v = result["vacancy"]
            status = "DUBLİKAT" if result["duplicate"] else "OK      "
            print(f"{status} {path.name}: {v['title']} | {v['company']} | {v['skills'][:5]}")
        except urllib.error.HTTPError as e:
            print(f"XƏTA {path.name}: {e.code} {e.read().decode()[:200]}")
        except Exception as e:
            print(f"XƏTA {path.name}: {e}")
    print(f"Bitdi: {len(files)} fayl göndərildi.")


if __name__ == "__main__":
    sys.exit(main())
