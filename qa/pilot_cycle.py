"""Браузерная проверка пилота отработок на временной базе."""
from pathlib import Path
import argparse
import json,sys,tempfile,threading,secrets
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from playwright.sync_api import sync_playwright,expect
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'console'))
from server import handler
from store import Store,checked
from student import StudentServer

BaseHTTPRequestHandler.log_message=lambda *args: None

def run(vkat, channel, lan=None):
    with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw,pw.chromium.launch(channel=channel) as browser:
        database=Path(tmp)/'qa.sqlite3'
        store=Store(database)
        student=StudentServer(store,vkat,0,lan)
        server=ThreadingHTTPServer(('127.0.0.1',0),handler(store,ROOT/'bank',secrets.token_urlsafe(32),student))
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            console=browser.new_page(accept_downloads=True)
            console.goto(f'http://127.0.0.1:{server.server_port}/')
            expect(console.locator('#template option')).to_have_count(len(list((ROOT/'bank').glob('*.json'))))
            errors=[]
            console.on('pageerror',lambda error: errors.append(str(error)))
            def issue(label,variant):
                console.click('#open-issue')
                console.fill('#student',label)
                console.select_option('#template',json.dumps([variant,1],separators=(',',':')))
                with console.expect_download() as downloaded:
                    console.click('#issue button')
                expect(card(label,1)).to_contain_text('Выдана')
                return Path(downloaded.value.path()).read_bytes()
            def card(label,revision):
                return console.locator('article').filter(has=console.locator('.summary',has_text=label).filter(has_text=f'Раунд {revision} ·'))
            def retire(label):
                row=card(label,1)
                row.locator('textarea').fill('Добавь короткий комментарий к первой задаче, поясняющий группировку.')
                row.get_by_role('button',name='Вернуть на доработку').click()
                console.click('#yes')
                expect(card(label,2)).to_contain_text('поясняющий группировку')
                expect(card(label,2)).to_contain_text('Выдана')
            def link_for(label,revision):
                row=card(label,revision)
                row.get_by_role('button',name='Создать ссылку').click()
                field=row.get_by_role('textbox',name='Персональная ссылка')
                expect(field).to_be_visible()
                return field.input_value()
            def accept(label):
                card(label,2).get_by_role('button',name='Зачесть').click()
                console.click('#yes')
                expect(card(label,2)).to_contain_text('Зачтена')
            def solve(pupil,assignment):
                tasks=assignment['template']['tasks']
                case=json.loads((ROOT/'qa/cases'/f"{assignment['template']['templateId']}.json").read_text(encoding='utf-8'))
                expect(pupil.locator('#makeup-student')).to_contain_text('раунд '+str(assignment['revision']))
                pupil.wait_for_function('VkatApp.state.pyodideReady',timeout=30000)
                expect(pupil.locator('#makeup-submit')).to_be_hidden()
                for i,task in enumerate(tasks):
                    pupil.select_option('#makeup-task',str(i))
                    if i==0 and assignment['revision']==1:
                        pupil.fill('#code-editor',case[task['id']]['wrong'])
                        pupil.click('#btn-run')
                        expect(pupil.locator('#result-mark')).to_have_class('result-mark err')
                    solution=case[task['id']]['ref']
                    if i==0 and assignment['revision']==2:
                        solution='# Разделяем имена по длине.\n'+solution
                    pupil.fill('#code-editor',solution)
                    pupil.click('#btn-run')
                    expect(pupil.locator('#makeup-count')).to_have_text(f'Решено {i+1} из {len(tasks)}')
                assert pupil.evaluate('VkatApp.state.completedTasks.size')==0
            def file_report(pupil,package,first):
                if first:
                    pupil.goto((vkat/'index.html').as_uri())
                    pupil.click('#btn-quick-start-create')
                pupil.click('#btn-makeups')
                pupil.set_input_files('#makeup-file',{'name':'dicts.vkat','mimeType':'application/json','buffer':package})
                solve(pupil,checked(package,'assignment'))
                with pupil.expect_download() as downloaded:
                    pupil.click('#makeup-submit')
                result=Path(downloaded.value.path()).read_bytes()
                checked(result,'report')
                pupil.click('#makeup-home')
                console.click('#open-import')
                console.set_input_files('#report',{'name':'dicts.vkat-report','mimeType':'application/json','buffer':result})
                console.click('#import button')
                expect(console.locator('#message')).to_contain_text('Отчёт принят')
                return result
            console.click('nav a[href="#service"]')
            console.click('#student-toggle')
            expect(console.locator('#student-status')).to_contain_text('Приём открыт')
            console.click('nav a[href="#journal"]')
            network='Пилот по ссылке'
            package=issue(network,'l1_dicts_a')
            assignment=checked(package,'assignment')
            pupil_net=browser.new_page()
            pupil_net.on('pageerror',lambda error: errors.append(str(error)))
            pupil_net.goto(link_for(network,1))
            pupil_net.click('#btn-quick-start-create')
            solve(pupil_net,assignment)
            pupil_net.click('#makeup-send')
            expect(pupil_net.locator('#makeup-status')).to_have_text('Отчёт принят')
            console.click('#refresh-history')
            expect(card(network,1)).to_contain_text('На проверке')
            retire(network)
            pupil_net.goto(link_for(network,2))
            solve(pupil_net,dict(assignment,revision=2))
            pupil_net.click('#makeup-send')
            expect(pupil_net.locator('#makeup-status')).to_have_text('Отчёт принят')
            console.click('#refresh-history')
            expect(card(network,2)).to_contain_text('На проверке')
            accept(network)

            console.click('nav a[href="#service"]')
            console.click('#student-toggle')
            expect(console.locator('#student-status')).to_have_text('Приём закрыт')
            console.click('nav a[href="#journal"]')
            files='Пилот файлом'
            pupil_file=browser.new_page(accept_downloads=True)
            pupil_file.on('pageerror',lambda error: errors.append(str(error)))
            package=issue(files,'l1_dicts_b')
            first_report=file_report(pupil_file,package,True)
            retire(files)
            with console.expect_download() as downloaded:
                card(files,2).get_by_role('link',name='Скачать .vkat').click()
            revision_two=Path(downloaded.value.path()).read_bytes()
            assert checked(package,'assignment')['assignmentId']==checked(revision_two,'assignment')['assignmentId']
            second_report=file_report(pupil_file,revision_two,False)
            assert json.loads(first_report)['reportId']!=json.loads(second_report)['reportId']
            accept(files)
            expect(console.locator('#student-status')).to_have_text('Приём закрыт')

            console.reload()
            expect(console.locator('article')).to_have_count(2)
            for label in (network,files):
                expect(card(label,2)).to_contain_text('Зачтена')
                row=card(label,2)
                row.locator('.summary').click()
                row.get_by_text('Прошлые раунды',exact=False).click()
                expect(row).to_contain_text('Раунд 1 · Возвращена')
                row.locator('details.report').first.locator('summary').click()
                expect(card(label,2).locator('pre').first).to_contain_text('Разделяем имена по длине')
            with Store(database).db() as db:
                received=db.execute('SELECT channel, COUNT(*) AS n FROM reports GROUP BY channel').fetchall()
                assert {row['channel']:row['n'] for row in received}=={'link':2,'file':2}
                assert db.execute('SELECT COUNT(DISTINCT id) FROM rounds').fetchone()[0]==2
            console.click('nav a[href="#service"]')
            console.click('#backup button')
            expect(console.locator('#message')).to_contain_text('Копия проверена')
            from backup import snapshot
            restored = snapshot(next((database.parent/'backups').glob('*.sqlite3')),
                                database.parent/'recovered.sqlite3', restore=True)
            assert Store(restored).history() == store.history()
            assert not errors,errors
            print('M7 OK: 2 pilot assignments, 4 rounds, 4 reports, 16 passed exercises, two returns and two accepts, history persisted')
        finally:
            student.stop()
            server.shutdown()
            server.server_close()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vkat", type=Path, default=ROOT.parent / "CONNECT-SYSTEM")
    parser.add_argument("--channel", default="msedge")
    parser.add_argument("--student-lan", help="Для проверки на этом ПК укажите локальный IPv4 с /32")
    args = parser.parse_args()
    run(args.vkat.resolve(), args.channel,args.student_lan)
