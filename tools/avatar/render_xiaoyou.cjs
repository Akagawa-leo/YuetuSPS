// Render only the metro inspector for the Unity panel and the offline page.
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const stage = process.argv[2] || path.resolve(__dirname, '../../LocalData/AssessmentAvatar');
const script = path.join(stage, 'xiaoyou.js');
const source = !process.argv[2] && !fs.existsSync(script)
    ? path.join(__dirname, 'runtime', 'xiaoyou.js') : script;
const {chromium} = require(require.resolve('playwright-core', {paths: [stage, __dirname]}));

async function render(browser) {
    const page = await browser.newPage({deviceScaleFactor: 1});
    try {
        const html = path.join(stage, 'render-' + process.pid + '.html');
        await page.route(/^https?:/, route => route.abort());
        fs.mkdirSync(stage, {recursive: true});
        fs.writeFileSync(html, '<meta charset="UTF-8"><script src="' +
            pathToFileURL(source).href + '"></script>', {flag:'wx'});
        try {
            await page.goto(pathToFileURL(html).href);
        } finally {
            fs.unlinkSync(html);
        }
        await page.addScriptTag({path:path.join(__dirname,'patrol-uniform.js')});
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
        fs.writeFileSync(path.join(stage, 'xiaoyou-patrol.png'), Buffer.from(pixels, 'base64'));
    } finally {
        await page.close();
    }
}

(async () => {
    const browser = await chromium.launch(process.env.BROWSER ?
        {executablePath: process.env.BROWSER} : {channel: 'msedge'});
    try {
        await render(browser);
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
