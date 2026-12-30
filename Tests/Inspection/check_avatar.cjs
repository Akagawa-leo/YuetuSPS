// Run after tools/Preview-Assessment.ps1. Covers both the bundled presenter and a private VRM import.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {pathToFileURL} = require('node:url');
const local = path.resolve(__dirname, '../../LocalData');
const avatar = path.join(local, 'AssessmentAvatar');
const {chromium} = require(require.resolve('playwright-core', {paths: [avatar, __dirname]}));
const preview = pathToFileURL(path.join(local, 'VoicePreview/index.html')).href;
const patrol = fs.existsSync(path.join(avatar,'xiaoyou-patrol.png'));

async function check(browser, webgl, imported) {
    const page = await browser.newPage({viewport: {width: 390, height: 844}});
    const errors = [];
    page.on('pageerror', err => errors.push(err.message));
    await page.route(/^https?:/, route => { errors.push('Network request'); return route.abort(); });
    if (!webgl) {
        await page.addInitScript(() => {
            const get = HTMLCanvasElement.prototype.getContext;
            HTMLCanvasElement.prototype.getContext = function(type, ...args) {
                return type.startsWith('webgl') ? null : get.call(this, type, ...args);
            };
        });
    }
    await page.goto(preview);
    await page.evaluate(() => { audio.muted = true; });
    await page.waitForFunction(() => audio.duration > 1);
    if (imported) await page.waitForFunction(() => !window.xiaoyouModules);
    assert.equal(await page.locator('canvas').isVisible(), imported && webgl);
    assert.equal(await page.locator('#face').isVisible(), !imported || !webgl);
    if (imported) {
        const atlas = fs.readFileSync(path.join(avatar, patrol ? 'xiaoyou-patrol.png' : 'xiaoyou.png'));
        assert.equal(await page.evaluate(() => typeof fitPatrolUniform === 'function'), patrol);
        assert.ok(await page.evaluate(data => getComputedStyle(face).backgroundImage.includes(data),
            atlas.toString('base64')), 'Wrong portrait for the selected outfit');
        if (webgl && patrol) {
            // Catch a stale or missing attachment even if the rest of the VRM still moves.
            const litHelmet = await page.evaluate(() => {
                const thumb = document.createElement('canvas');
                thumb.width = thumb.height = 80;
                const ctx = thumb.getContext('2d');
                ctx.drawImage(canvas,0,0,80,80);
                const data = ctx.getImageData(32,10,16,7).data;
                let count = 0;
                for (let i=0;i<data.length;i+=4) {
                    if (data[i]>155 && data[i+1]>155 && data[i+2]>155 && data[i+3]>180) count++;
                }
                return count;
            });
            assert.ok(litHelmet > 30, 'Missing white hard hat');
        }
    }
    assert.ok(await page.evaluate(() => document.body.scrollWidth <= innerWidth));
    await page.evaluate(() => {
        window.mouths = new Set();
        if (actor) {
            const render = actor.apply;
            actor.apply = pose => { mouths.add(pose.mouth); render(pose); };
        } else {
            new MutationObserver(() => mouths.add(face.style.backgroundPositionX))
                .observe(face, {attributes: true});
        }
    });
    await page.locator('#toggle').click();
    await page.waitForFunction(() => audio.currentTime > .5 && mouths.size > 1);
    await page.locator('#toggle').click();
    assert.equal(await page.evaluate(() => audio.paused), true);
    await page.locator('#speed').click();
    assert.equal(await page.evaluate(() => audio.playbackRate), 1.25);
    await page.locator('input').evaluate(input => {
        input.value = '970';
        input.dispatchEvent(new Event('input'));
    });
    assert.ok(await page.evaluate(() => audio.currentTime > .95 * audio.duration));
    await page.locator('#toggle').click();
    await page.waitForFunction(() => audio.ended);
    await page.locator('#toggle').click();
    await page.waitForFunction(() => !audio.paused && audio.currentTime < 2);
    assert.deepEqual(errors, []);
    await page.close();
    console.log('PASS', imported && webgl ? 'live VRM' : 'atlas', 'offline playback, mouth motion, pause, speed, seek, end and replay');
}

(async () => {
    const browser = await chromium.launch(process.env.BROWSER ?
        {executablePath: process.env.BROWSER} : {channel: 'msedge'});
    try {
        const imported = ['xiaoyou.js', 'xiaoyou.png'].every(name => fs.existsSync(path.join(avatar, name)));
        await check(browser, true, imported);
        if (imported) await check(browser, false, true);
    } finally {
        await browser.close();
    }
})().catch(error => {console.error(error);process.exitCode=1;});
