"""Собрать публичную консоль и проверить распакованный выпуск."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.request import Request, urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
FILES = """
README.md requirements.txt run-console.bat
console/backup.py console/server.py console/store.py console/student.py
console/web/console.js console/web/console.css console/web/index.html
contracts/v1.schema.json contracts/v2.schema.json examples/template.json examples/template-v2.json examples/dicts.vkat examples/dicts.vkat-report examples/progress.json
viewer/index.html viewer/assignment.js viewer/viewer.js viewer/viewer.css
docs/architecture.md docs/bank-coverage.md docs/content-plan.md docs/contracts.md docs/operations-m8.md
docs/teacher-guide.md docs/pilot-m7.md docs/roadmap.md docs/student-pilot.md
""".split()


def smoke(folder):
    proc = subprocess.Popen([sys.executable, "-B", "console/server.py", "--port", "0"],
                            cwd=folder, stdout=subprocess.PIPE, text=True)
    try:
        origin = proc.stdout.readline().strip().rstrip("/")
        assert origin.startswith("http://127.0.0.1:")
        with urlopen(origin + "/state", timeout=10) as response:
            state = json.load(response)
        template, = state["templates"]
        assert template["id"] == "dicts_a" and state["rounds"] == []

        def post(path, body):
            req = Request(origin + path, json.dumps(body).encode(), headers={
                "Origin": origin, "X-Console-Token": state["token"], "Content-Type": "application/json"})
            with urlopen(req, timeout=10) as response:
                return json.load(response)

        assignment = post("/issue", dict(templateId=template["id"], templateVersion=template["version"],
                                         studentLabel="QA", allowHints=True, dueAt=None))
        report = json.loads((folder / "examples/dicts.vkat-report").read_text("utf8"))
        report["assignmentId"] = assignment["assignmentId"]
        assert post("/reports", report)["duplicate"] is False
        assert post("/reports", report)["duplicate"] is True
        assert (folder / "data/backups" / post("/backup", {})["file"]).is_file()
    finally:
        proc.terminate()
        proc.wait(timeout=10)


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT / "console"))
    from store import checked
    for name, kind in [("template.json", "template"), ("template-v2.json", "template"), ("dicts.vkat", "assignment"),
                       ("progress.json", "progress"), ("dicts.vkat-report", "report")]:
        checked((ROOT / "examples" / name).read_bytes(), kind)
    archive = ROOT / "dist/vkat-makeups.zip"
    archive.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as out:
        for name in FILES:
            source = ROOT / name
            assert source.resolve() == source
            out.writestr(name, source.read_bytes())
    with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(archive) as package:
        assert package.testzip() is None
        package.extractall(tmp)
        smoke(Path(tmp))
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    archive.with_suffix(".zip.sha256").write_text(f"{digest}  {archive.name}\n", encoding="ascii", newline="\n")
    print("Release smoke OK", digest)
