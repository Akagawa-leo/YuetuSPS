#!/usr/bin/env python3
"""Optional real-browser acceptance smoke. Requires Python Playwright + Chromium."""
import csv
import io
import json
from pathlib import Path
import socket
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPORTS = HERE / 'outputs'
REPORTS.mkdir(exist_ok=True)


def wait_port(port):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=.1):
                return
        except OSError:
            time.sleep(.05)
    raise RuntimeError('server did not start')


def run(port=8137):
    server = subprocess.Popen(['node', str(ROOT / 'serve.cjs'), str(port)],
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        wait_port(port)
        with sync_playwright() as p:
            chromium = Path('/home/cgb/.cache/ms-playwright/chromium-1223/chrome-linux64/chrome')
            launch = {'headless': True}
            if chromium.exists():
                launch['executable_path'] = str(chromium)
            browser = p.chromium.launch(**launch)
            page = browser.new_page(viewport={'width': 1280, 'height': 900}, accept_downloads=True)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.goto(f'http://127.0.0.1:{port}/CrackLab.html', wait_until='load')
            page.wait_for_function("document.querySelector('#status').textContent.length > 0", timeout=30000)
            assert page.locator('#error').inner_text() == ''
            # Exercise a real constant-pressure step then inspect its exported state.
            page.fill('#seed', '42')
            page.fill('#pressure', '0.15')
            page.click('#reset')
            page.fill('#seconds', '1')
            page.click('#step')
            page.wait_for_function("document.querySelector('#stop').disabled === true && document.querySelector('#status').textContent.includes('预览')", timeout=50000)
            assert page.locator('#error').inner_text() == ''
            with page.expect_download() as dl:
                page.click('#json')
            state = json.loads(Path(dl.value.path()).read_text())
            assert state['version'] == '4.0' and state['time'] >= 1 and len(state['edges']) > 0
            assert len(state['damage']) == 251 * 251 and len(state['stress']) == 251 * 251 * 3
            assert state['grid']['n'] == 251
            (REPORTS / 'browser-state.json').write_text(json.dumps(state, ensure_ascii=False, indent=2))
            # Each result layer must render and layer switching must not advance simulation time.
            for layer in ['material', 'stress', 'direction', 'skeleton', 'mask', 'damage']:
                page.select_option('#layer', layer)
                assert page.locator('#error').inner_text() == ''
                assert len(page.locator('#legend').inner_text()) > 0
            page.select_option('#layer', 'opening')
            visible_opening = page.evaluate("""() => {
                const c=document.getElementById('plot'), a=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
                let strong=0; for(let i=0;i<a.length;i+=4) if(a[i]<130 && a[i+1]<100) strong++; return strong;
            }""")
            assert visible_opening > 10 and '视觉放大' in page.locator('#legend').inner_text()
            page.select_option('#layer', 'mask')
            physical_alpha = page.evaluate("""() => {
                const c=document.getElementById('plot'), a=c.getContext('2d').getImageData(0,0,c.width,c.height).data;
                let covered=0; for(let i=3;i<a.length;i+=4) if(a[i]>0) covered++; return covered;
            }""")
            assert physical_alpha > 0 and '亚像素' in page.locator('#legend').inner_text()
            page.select_option('#layer', 'opening')
            with page.expect_download() as dl:
                page.click('#json')
            after = json.loads(Path(dl.value.path()).read_text())
            assert after['time'] == state['time'] and after['damage'] == state['damage'] and after['stress'] == state['stress']
            with page.expect_download() as dl:
                page.click('#csv')
            rows = list(csv.DictReader(io.StringIO(Path(dl.value.path()).read_text(encoding='utf-8'))))
            assert len(rows) >= 2 and float(rows[-1]['time_s']) == float(state['time'])
            assert float(rows[-1]['pressure_MPa']) == .15
            page.select_option('#layer', 'skeleton')
            with page.expect_download() as dl:
                page.click('#png')
            skeleton = Path(dl.value.path()).read_bytes()
            assert skeleton.startswith(b'\x89PNG\r\n\x1a\n')
            (REPORTS / 'skeleton.png').write_bytes(skeleton)
            with page.expect_download() as dl:
                page.click('#unity')
            png = Path(dl.value.path()).read_bytes()
            assert png.startswith(b'\x89PNG\r\n\x1a\n')
            (REPORTS / 'unity-crack.png').write_bytes(png)
            # Restore a saved state after resetting to a different pressure.
            page.fill('#pressure', '0')
            page.click('#reset')
            page.set_input_files('#restore', str(REPORTS / 'browser-state.json'))
            page.wait_for_function("document.querySelector('#status').textContent.includes('1.000')", timeout=15000)
            assert abs(float(state['time']) - 1) < 1e-6
            assert float(page.input_value('#pressure')) == .15
            assert page.locator('#error').inner_text() == ''
            page.screenshot(path=str(REPORTS / 'browser.png'), full_page=True)
            assert not errors, errors
            browser.close()
            print('PASS browser: controls, export, layers, PNG, restore; 0 page errors', flush=True)
    finally:
        server.terminate()
        try:
            server.wait(timeout=3)
        except subprocess.TimeoutExpired:
            server.kill()


if __name__ == '__main__':
    run()
