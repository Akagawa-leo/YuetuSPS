#!/usr/bin/env python3
"""Offline acceptance for the single project entry page (requires Playwright Chromium)."""
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[3]
OUT = Path(__file__).resolve().parent / 'validation'


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1280, 'height': 1050})
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.goto((ROOT / 'index.html').as_uri(), wait_until='load')
        assert page.locator('#normal-stats').inner_text().startswith('储水 3.505 m³')
        assert page.locator('#blocked-stats').inner_text().startswith('储水 3.540 m³')
        assert page.locator('#water-max').inner_text() == '62.49 kPa'
        normal = page.locator('#normal').evaluate('(c) => Array.from(c.getContext("2d").getImageData(0,0,c.width,c.height).data).filter((x,i)=>i%4!==3).reduce((a,x,i)=>a+x*(i+1),0)')
        blocked = page.locator('#blocked').evaluate('(c) => Array.from(c.getContext("2d").getImageData(0,0,c.width,c.height).data).filter((x,i)=>i%4!==3).reduce((a,x,i)=>a+x*(i+1),0)')
        assert normal != blocked
        page.locator('#water-time').fill('0')
        page.locator('#water-time').dispatch_event('input')
        assert page.locator('#normal-stats').inner_text().startswith('储水 0.000 m³')
        page.locator('#water-time').fill('30')
        page.locator('#water-time').dispatch_event('input')
        assert page.locator('#water-t').inner_text() == '1800 s'
        assert page.locator('#wall-stress').inner_text().startswith('内表面：环向 2.890 MPa')
        assert '裂段 0' in page.locator('#wall-state').inner_text()
        page.locator('#wall-time').fill('4')
        page.locator('#wall-time').dispatch_event('input')
        assert '0.000223' in page.locator('#wall-state').inner_text()
        page.locator('#wall-play').click()
        assert page.locator('#wall-play').inner_text() == '暂停'
        page.locator('#wall-play').click()
        # All links must resolve locally; inline implementation has no network dependency.
        missing = page.locator('a[href]').evaluate_all('(els) => els.map(a=>a.getAttribute("href")).filter(h=>!h.startsWith("#"))')
        for rel in missing:
            assert (ROOT / rel.split('#')[0]).exists(), rel
        assert '5 条裂缝 · 13 条裂段' in page.locator('#global-state').inner_text()
        before = page.locator('#global-canvas').evaluate('(c) => c.toDataURL()')
        page.locator('#camera-on').uncheck()
        page.locator('#camera-z').fill('5')
        assert '5 条裂缝 · 13 条裂段' in page.locator('#global-state').inner_text()
        # Re-enable at the original camera coordinates: the same overlay should return.
        page.locator('#camera-z').fill('3')
        page.locator('#camera-on').check()
        assert page.locator('#global-canvas').evaluate('(c) => c.toDataURL()') == before
        page.locator('#global-time').fill('0')
        assert '0 条裂缝 · 0 条裂段' in page.locator('#global-state').inner_text()
        page.locator('#global-time').fill('20')
        assert '平均损伤 0.6238' in page.locator('#long-state').inner_text()
        assert '0.4454' in page.locator('#long-cycle').inner_text()
        assert page.locator('#day-crack-image').evaluate('(img) => img.complete && img.naturalWidth') >= 800
        page.locator('#long-time').fill('0')
        page.locator('#long-time').dispatch_event('input')
        assert page.locator('#long-t').inner_text() == '0 小时'
        page.locator('#long-time').fill('24')
        page.locator('#long-time').dispatch_event('input')
        page.screenshot(path=str(OUT / 'demo.png'), full_page=True)
        assert not errors, errors
        browser.close()
        print('PASS entry page: offline data, two water fields differ, sliders, wall coupling, local links, 0 errors')


if __name__ == '__main__':
    main()
