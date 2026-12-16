"""Аудит банка через адаптер отработок и браузерный CodeChecker ВКАТа."""
import argparse
import functools
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "console"))
from store import Store, checked


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


def audit(vkat, browser_channel):
    packages = sorted((ROOT / "bank").glob("*.json"))
    cases = ROOT / "qa/cases"
    expected = {path.stem for path in packages}
    if expected != {path.stem for path in cases.glob("*.json")}:
        raise ValueError("Для каждого банковского файла требуется свой набор решений.")

    handler = functools.partial(Quiet, directory=str(vkat))
    with tempfile.TemporaryDirectory() as temp, ThreadingHTTPServer(("127.0.0.1", 0), handler) as server:
        store = Store(Path(temp) / "audit.sqlite3")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as pw, pw.chromium.launch(channel=browser_channel) as browser:
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.wait_for_function("window.VkatApp?.state.pyodideReady", timeout=60000)
                topics = set(page.evaluate("window.VkatApp.state.topics.map(topic => topic.id)"))
                totals = dict(ref=0, wrong=0, starter=0)
                failures = []
                checked_topics = set()
                for path in packages:
                    template = checked(path.read_bytes(), "template")
                    if template["topicId"] not in topics or template["templateId"] != path.stem.replace("-", "_"):
                        raise ValueError(f"{path.name} содержит неизвестную тему или неподходящий templateId.")
                    checked_topics.add(template["topicId"])
                    assignment = store.issue(template, "Аудит", True, None)
                    fixture = json.loads((cases / path.name).read_text(encoding="utf-8"))
                    if set(fixture) != {task["id"] for task in template["tasks"]}:
                        raise ValueError(f"{path.name} не совпадает с набором эталонов.")
                    results = page.evaluate("""
                        async ({ assignment, fixture }) => {
                            const api = Vkat.get('makeupContract');
                            const parsed = api.parse(JSON.stringify(assignment));
                            const results = [];
                            for (const entry of parsed.template.tasks) {
                                const task = api.toTask(entry, parsed.allowHints);
                                const codes = { ...fixture[entry.id], starter: task.starterCode };
                                for (const kind of ['ref', 'wrong', 'starter']) {
                                    const result = await CodeChecker.checkSolution(codes[kind], task);
                                    results.push({ id: entry.id, kind, passed: result.passed,
                                                   technical: result.isSandboxError, sub: result.sub });
                                }
                            }
                            return results;
                        }
                    """, {"assignment": assignment, "fixture": fixture})
                    for result in results:
                        kind = result["kind"]
                        if result.get("technical") or result["passed"] != (kind == "ref"):
                            failures.append(f"{path.stem}/{result['id']} · {kind} · {result['sub']}")
                        else:
                            totals[kind] += 1
                print(f"{len(packages)} комплектов · {len(checked_topics)}/{len(topics)} тем · {totals}", flush=True)
                for failure in failures:
                    print(failure, flush=True)
                return int(bool(failures))
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vkat", type=Path, default=ROOT.parent / "CONNECT-SYSTEM")
    parser.add_argument("--channel", default="msedge")
    arguments = parser.parse_args()
    raise SystemExit(audit(arguments.vkat.resolve(), arguments.channel))
