"""Проверка v2 на локальном ВКАТе с временной базой и профилем."""
from pathlib import Path
import argparse
import sys
import tempfile

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "console"))
from store import Store, checked, encode
from student import StudentServer

PAIR = """def pair(data):
    if not data:
        raise ValueError()
    return data[::-1]"""
TOTAL = """s = 0
while True:
    try:
        s += int(input())
    except EOFError:
        break
print(s)"""
BOX = """class Scale:
    def __init__(self, factor):
        self.factor = factor
    def apply(self, x):
        return self.factor * x

class Double(Scale):
    def __init__(self):
        super().__init__(2)

def factory(name):
    if name == "double":
        return Double()
    raise ValueError()

class Box:
    def __init__(self, strategy):
        self.strategy = strategy
    def replace(self, strategy):
        self.strategy = strategy
    def apply(self, x):
        return self.strategy.apply(x)"""


def run(vkat):
    assert (ROOT/'viewer/assignment.js').read_text('utf8') == (vkat/'app/makeup-contract.js').read_text('utf8')
    template = checked((ROOT/'examples/template-v2.json').read_bytes(), 'template')
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw, pw.chromium.launch(channel="msedge") as browser:
        store = Store(Path(tmp)/'qa.sqlite3')
        packet = store.issue(template, 'QA', True, None)
        uid = packet['assignmentId']
        server = StudentServer(store, vkat, 0)
        page = browser.new_page()
        try:
            page.goto(server.start() + '/#makeup=' + store.issue_key(uid, 1))
            page.click('#btn-quick-start-create')
            expect(page.locator('#makeup-student')).to_contain_text('QA')
            page.wait_for_function('VkatApp.state.pyodideReady', timeout=60000)
            for i, (good, bad) in enumerate([
                (PAIR, PAIR.replace('data[::-1]', 'list(data[::-1])')),
                (TOTAL, TOTAL.replace('print(s)', 'print(2)')),
                (BOX, BOX.replace('self.strategy = strategy', 'self.strategy = Scale(3)'))
            ]):
                page.select_option('#makeup-task', str(i))
                page.fill('#code-editor', bad)
                page.click('#btn-run')
                expect(page.locator('#result-mark')).to_have_class('result-mark err')
                page.fill('#code-editor', good)
                page.click('#btn-run')
                expect(page.locator('#makeup-count')).to_have_text(f'Решено {i+1} из 3')
            page.click('#makeup-send')
            expect(page.locator('#makeup-status')).to_have_text('Отчёт принят')
            with page.expect_download() as downloaded:
                page.click('#makeup-submit')
            report = Path(downloaded.value.path()).read_bytes()
            assert store.import_report(report)['duplicate']
            assert all(i['attempts'] == 2 for i in checked(report, 'report')['items'])
            second = store.decide(uid, 1, 'returned', 'QA')
        finally:
            server.stop()
        viewer = browser.new_page()
        viewer.goto((ROOT/'viewer/index.html').as_uri())
        viewer.set_input_files('#assignment', dict(name='qa.vkat', mimeType='application/json', buffer=encode(packet).encode()))
        viewer.set_input_files('#report', dict(name='qa.vkat-report', mimeType='application/json', buffer=report))
        viewer.click('#files button')
        expect(viewer.locator('#totals')).to_contain_text('Решено 3 из 3')
        offline = browser.new_page()
        offline.goto((vkat/'index.html').as_uri())
        offline.click('#btn-quick-start-create')
        offline.click('#btn-makeups')
        offline.set_input_files('#makeup-file', dict(name='qa.vkat', mimeType='application/json', buffer=encode(second).encode()))
        expect(offline.locator('#makeup-student')).to_contain_text('раунд 2')
        offline.wait_for_function('VkatApp.state.pyodideReady', timeout=60000)
        for i, good in enumerate([PAIR, TOTAL, BOX]):
            offline.select_option('#makeup-task', str(i))
            offline.fill('#code-editor', good)
            offline.click('#btn-run')
            expect(offline.locator('#makeup-count')).to_have_text(f'Решено {i+1} из 3')
        with offline.expect_download() as downloaded:
            offline.click('#makeup-submit')
        store.import_report(Path(downloaded.value.path()).read_bytes())
        store.decide(uid, 2, 'accepted', '')
        assert [x['status'] for x in store.history()] == ['accepted', 'returned']
        print('v2 OK: link, tuple, EOF, OOP, 3 wrong rejected, viewer, offline resubmission, accepted')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--vkat', type=Path, default=ROOT.parent/'CONNECT-SYSTEM')
    run(parser.parse_args().vkat.resolve())
