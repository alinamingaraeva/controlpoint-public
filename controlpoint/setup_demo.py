import argparse
import secrets
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Создать локальные настройки ControlPoint.")
    parser.add_argument("--show", action="store_true", help="Вывести демонстрационный пароль в терминал.")
    args = parser.parse_args()
    path = Path(".env")
    existing = path.read_text(encoding="utf-8") if path.exists() else ""
    names = ("POSTGRES_PASSWORD", "CONTROLPOINT_SECRET", "CONTROLPOINT_DEMO_PASSWORD")
    lines = existing.splitlines()
    values = {}
    for name in names:
        indices = [index for index, line in enumerate(lines) if line.startswith(name + "=")]
        value = lines[indices[-1]].partition("=")[2].strip().strip("\"'") if indices else ""
        if not value:
            value = secrets.token_urlsafe(32)
            if indices:
                lines[indices[-1]] = f"{name}={value}"
            else:
                lines.append(f"{name}={value}")
        values[name] = value
    content = "\n".join(lines) + "\n"
    if content != existing:
        path.write_text(content, encoding="utf-8")
    if args.show:
        print(values["CONTROLPOINT_DEMO_PASSWORD"])
    else:
        print("Настройки сохранены в .env. Для просмотра локального пароля добавьте --show.")


if __name__ == "__main__":
    main()
