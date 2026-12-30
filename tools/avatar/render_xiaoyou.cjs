// One-time import. Render the actual VRM to the same layout as the built-in Unity portrait.
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const stage = process.argv[2] || path.resolve(__dirname, '../../LocalData/AssessmentAvatar');
const {chromium} = require(require.resolve('playwright-core', {paths: [stage, __dirname]}));

async function render(browser, patrol) {
    const page = await browser.newPage({deviceScaleFactor: 1});
    try {
        const html = path.join(stage, 'render-' + process.pid + '.html');
        await page.route(/^https?:/, route => route.abort());
        fs.writeFileSync(html, '<meta charset="UTF-8"><script src="xiaoyou.js"></script>', {flag:'wx'});
        try {
            await page.goto(pathToFileURL(html).href);
        } finally {
            fs.unlinkSync(html);
        }
        if (patrol) await page.addScriptTag({path:path.join(__dirname,'patrol-uniform.js')});
        await page.addScriptTag({path:path.join(__dirname,'xiaoyou-player.js')});
        const pixels = await page.evaluate(async () => {
            const canvas = document.createElement('canvas');
            const avatar = await createXiaoyou(canvas, 320);
            const sheet = document.createElement('canvas');
            sheet.width = 1280;
            sheet.height = 640;
            const ctx = sheet.getContext('2d');
            const seen = new Set();
            for (let blink = 0; blink < 2; blink++) {
                for (let level = 0; level < 4; level++) {
                    avatar.apply({...xiaoyouPose(level, 0, 0, false), noLife: true, blink});
                    ctx.drawImage(canvas, 320 * level, 320 * blink, 320, 320);
                    seen.add(canvas.toDataURL());
                }
            }
            avatar.destroy();
            if (seen.size !== 8) throw new Error('Expected eight distinct eye and mouth combinations.');
            return sheet.toDataURL('image/png').split(',')[1];
        });
        const name = patrol ? 'xiaoyou-patrol.png' : 'xiaoyou.png';
        fs.writeFileSync(path.join(stage, name), Buffer.from(pixels, 'base64'));
    } finally {
        await page.close();
    }
}

(async () => {
    const browser = await chromium.launch(process.env.BROWSER ?
        {executablePath: process.env.BROWSER} : {channel: 'msedge'});
    try {
        // A full ZIP import runs in staging. A local re-fit leaves the original atlas intact.
        if (process.argv[2]) await render(browser, false);
        await render(browser, true);
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
