"""М9. Навигация и управление выдачами на временной базе с закрытым банком."""
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from pathlib import Path
from playwright.sync_api import expect
from pilot_cycle import (ROOT, Store, StudentServer, ThreadingHTTPServer, checked,
                         handler, secrets, sync_playwright, tempfile, threading)


def check(page, store):
    def fit():
        for width in (360, 768, 1360):
            page.set_viewport_size(dict(width=width, height=800))
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (page.url, width)

    def click(name):
        page.get_by_role('button', name=name, exact=True).click()

    page.set_default_timeout(12000)
    expect(page.locator('#welcome')).to_be_visible()
    fit()
    page.click('#help')
    expect(page.locator('#help-dialog')).to_be_visible()
    page.keyboard.press('Escape')
    page.click('nav a[href="#catalog"]')
    page.fill('#catalog-search', 'слОвари')
    page.select_option('#variant', 'Б')
    tile = page.locator('.tile').filter(has=page.get_by_role('heading', name='Словари · Вариант Б', exact=True))
    expect(tile).to_have_count(1)
    expect(page.locator('.tile h3', has_text='Вариант А')).to_have_count(0)
    tile.locator('summary').click()
    expect(tile.locator('li')).to_have_count(4)
    fit()
    tile.locator('button').click()
    expect(page.locator('#template option:checked')).to_contain_text('Вариант Б')
    page.fill('#student', 'Яна')
    page.fill('#due', '2020-01-01T10:00')
    page.click('#issue button')
    expect(page.locator('#issue .error')).to_contain_text('позже')
    fit()
    page.fill('#due', '')
    expect(page.locator('#due')).to_have_value('')
    with page.expect_download() as download:
        page.click('#issue button')
    package = checked(Path(download.value.path()).read_bytes(), 'assignment')
    assert package['template']['templateId'] == 'l1_dicts_b'
    expect(page.locator('article')).to_contain_text('Яна')
    page.click('#indicator')
    fit()
    page.click('#student-toggle')
    expect(page.locator('#student-status')).to_have_text('Приём открыт')
    page.click('nav a[href="#journal"]')
    click('Создать ссылку')
    field = page.locator('.link-field input')
    first = field.input_value()
    fit()
    click('Заменить ссылку')
    page.click('#yes')
    expect(field).not_to_have_value(first)
    click('Отозвать ссылку')
    page.click('#yes')
    expect(field).to_have_count(0)
    click('Отменить выдачу')
    click('Назад')
    expect(page.locator('.status')).to_have_text('Выдана')
    click('Отменить выдачу')
    page.click('#yes')
    expect(page.locator('.status')).to_have_text('Отменена')
    click('Ещё одна выдача ученику')
    expect(page.locator('#student')).to_have_value('Яна')
    expect(page.locator('#template option:checked')).to_contain_text('Вариант Б')
    page.keyboard.press('Escape')
    today = datetime.now(timezone.utc)
    def days_ago(n):
        return (today - timedelta(days=n)).isoformat(timespec='seconds').replace('+00:00', 'Z')

    with patch('store.now', return_value=days_ago(2)):
        store.issue(package['template'], 'Анна', True, days_ago(1))
    page.click('#refresh-history')
    expect(page.locator('article')).to_have_count(2)
    page.select_option('#sort','student')
    expect(page.locator('article').first).to_contain_text('Анна')
    page.click('[data-filter=overdue]')
    expect(page.locator('article')).to_contain_text('Просрочено')
    page.fill('#query','яна')
    page.click('#reset')
    page.click('[data-filter=revoked]')
    expect(page.locator('article')).to_contain_text('Яна')
    page.reload()
    expect(page.locator('article')).to_have_count(2)
    expect(page.locator('.revoked')).to_have_count(1)


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw, pw.chromium.launch(channel='msedge') as browser:
        store = Store(Path(tmp)/'qa.sqlite3')
        student = StudentServer(store, ROOT.parent/'CONNECT-SYSTEM', 0)
        server = ThreadingHTTPServer(('127.0.0.1', 0), handler(store, ROOT/'bank', secrets.token_urlsafe(32), student))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            page = browser.new_page()
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            check(page, store)
            assert not errors, errors
            print('M9 OK: navigation, catalog, issue, links, cancellation, filters, 360/768/1360')
        finally:
            student.stop()
            server.shutdown()
            server.server_close()
