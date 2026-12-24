"""Detect the technology stack and the verification commands a project already defines."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List

_SCRIPTS = re.compile(r"^(?:test|build|lint|type-?check|check|e2e|cypress|playwright|vet|format:check)(?:[:\-].*)?$")


def _json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:200000]
    except OSError:
        return ""


def _scan(root: Path, label: str) -> Dict:
    stack, commands = [], []

    def cmd(command, source):
        commands.append({"command": command, "source": label + source, "cwd": label.rstrip("/") or "."})

    package = root / "package.json"
    if package.is_file():
        data = _json(package)
        deps = {}
        for key in ("dependencies", "devDependencies"):
            if isinstance(data.get(key), dict):
                deps.update(data[key])
        stack.append("Node.js")
        for name, title in (("typescript", "TypeScript"), ("vue", "Vue.js"), ("react", "React"), ("next", "Next.js"),
                            ("express", "Express"), ("@nestjs/core", "NestJS"), ("@playwright/test", "Playwright"),
                            ("cypress", "Cypress")):
            if name in deps:
                stack.append(title)
        tool = "pnpm" if (root / "pnpm-lock.yaml").exists() else "yarn" if (root / "yarn.lock").exists() else "npm"
        for name in (data.get("scripts") if isinstance(data.get("scripts"), dict) else {}):
            if _SCRIPTS.match(name):
                cmd("%s run %s" % (tool, name), "package.json")
    composer = root / "composer.json"
    if composer.is_file():
        data = _json(composer)
        stack.append("PHP")
        if (root / "artisan").is_file():
            stack.append("Laravel")
            cmd("php artisan test", "artisan")
        elif (root / "phpunit.xml").is_file() or (root / "phpunit.xml.dist").is_file():
            cmd("vendor/bin/phpunit", "phpunit.xml")
        for name in (data.get("scripts") if isinstance(data.get("scripts"), dict) else {}):
            if _SCRIPTS.match(name):
                cmd("composer run %s" % name, "composer.json")
    if (root / "go.mod").is_file():
        stack.append("Go")
        for command in ("go build ./...", "go vet ./...", "go test ./..."):
            cmd(command, "go.mod")
    python = [n for n in ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "tox.ini", "pytest.ini") if (root / n).is_file()]
    if python or any(any(root.glob(p)) for p in ("*.py", "*/__init__.py", "tests/test_*.py")):
        stack.append("Python")
        blob = "".join(_text(root / n) for n in python)
        if "pytest" in blob or (root / "conftest.py").is_file():
            cmd("python3 -m pytest", python[0] if python else "conftest.py")
        elif (root / "tests").is_dir() or list(root.glob("test_*.py")):
            cmd("python3 -m unittest discover" + (" -s tests" if (root / "tests").is_dir() else ""), "tests")
    if (root / "Cargo.toml").is_file():
        stack.append("Rust")
        cmd("cargo test", "Cargo.toml")
    if (root / "pom.xml").is_file():
        stack.append("Java")
        cmd("mvn test", "pom.xml")
    for name in ("Makefile", "makefile"):
        if (root / name).is_file():
            for target in re.findall(r"^([A-Za-z][\w-]*)\s*:(?!=)", _text(root / name), re.M):
                if _SCRIPTS.match(target):
                    cmd("make %s" % target, name)
            break
    for name in ("docker-compose.yml", "docker-compose.yaml", "compose.yaml", "compose.yml"):
        if (root / name).is_file():
            stack.append("Docker Compose")
            break
    return {"stack": stack, "commands": commands}


def detect(root) -> Dict:
    """Scan the root and, for monorepos, up to two levels of package directories."""
    root = Path(root)
    result = _scan(root, "")
    folders: List[Path] = []
    for pattern in ("*", "apps/*", "packages/*", "services/*"):
        folders += [p for p in sorted(root.glob(pattern)) if p.is_dir() and not p.is_symlink()
                    and not p.name.startswith(".") and p.name not in ("node_modules", "vendor")]
    for folder in folders[:60]:
        if any((folder / n).is_file() for n in ("package.json", "composer.json", "go.mod", "pyproject.toml", "Cargo.toml", "pom.xml")):
            nested = _scan(folder, folder.relative_to(root).as_posix() + "/")
            result["stack"] += [s for s in nested["stack"] if s not in result["stack"]]
            result["commands"] += nested["commands"]
    result["commands"] = result["commands"][:30]
    result["note"] = "Commands come from project files. Read their definition before running them."
    return result
