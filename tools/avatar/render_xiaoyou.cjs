// One-time import. Render the actual VRM to the same layout as the built-in Unity portrait.
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const stage = process.argv[2];
const {chromium} = require(require.resolve('playwright-core', {paths: [stage, __dirname]}));

(async () => {
    const browser = await chromium.launch(process.env.BROWSER ?
        {executablePath: process.env.BROWSER} : {channel: 'msedge'});
    try {
        const page = await browser.newPage({deviceScaleFactor: 1});
        const html = path.join(stage, 'render.html');
        fs.copyFileSync(path.join(__dirname, 'xiaoyou-player.js'), path.join(stage, 'player.js'));
        fs.writeFileSync(html, '<meta charset="UTF-8"><script src="xiaoyou.js"></script><script src="player.js"></script>');
        await page.route(/^https?:/, route => route.abort());
        await page.goto(pathToFileURL(html).href);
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
        fs.writeFileSync(path.join(stage, 'xiaoyou.png'), Buffer.from(pixels, 'base64'));
    } finally {
        await browser.close();
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
