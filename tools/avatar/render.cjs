// Requires Node.js and playwright-core. Set BROWSER to a Chromium executable, or use Edge.
const fs = require('node:fs');
const path = require('node:path');
const {chromium} = require('playwright-core');

(async () => {
    const svg = fs.readFileSync(path.join(__dirname, 'presenter.svg'), 'utf8');
    const browser = await chromium.launch(process.env.BROWSER ?
        {executablePath: process.env.BROWSER} : {channel: 'msedge'});
    try {
        const page = await browser.newPage();
        const pixels = await page.evaluate(async source => {
            const sheet = document.createElement('canvas');
            sheet.width = 1280;
            sheet.height = 640;
            const ctx = sheet.getContext('2d');
            for (let row = 0; row < 2; row++) {
                for (let pose = 0; pose < 4; pose++) {
                    // The eye nodes are cloned by SVG <use>, which isolates ancestor selectors.
                    const svg = source.replace('data-mouth="0"', 'data-mouth="' + pose + '"')
                        .replace('</style>', (row ? '#eye{display:none} #blink{display:inline}' : '') + '</style>');
                    const frame = new Image();
                    frame.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent(svg);
                    await frame.decode();
                    ctx.drawImage(frame, pose * 320, row * 320);
                }
            }
            return sheet.toDataURL('image/png').split(',')[1];
        }, svg);
        fs.writeFileSync(path.join(__dirname, '../../Assets/Resources/AssessmentPresenter.png'),
            Buffer.from(pixels, 'base64'));
    } finally {
        await browser.close();
    }
})().catch(e => {console.error(e);process.exitCode=1;});
