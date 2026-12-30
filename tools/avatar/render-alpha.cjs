// Offline VRM presenter for inspection_video. No second voice or wall clock.
// From the repo root: node tools/avatar/render-alpha.cjs --help
'use strict';
const fs = require('node:fs');
const path = require('node:path');
const os = require('node:os');
const {createHash} = require('node:crypto');
const {pathToFileURL} = require('node:url');
const {parseArgs} = require('node:util');

const stage = path.resolve(__dirname, '../../LocalData/AssessmentAvatar');
const runtime = path.join(stage, 'xiaoyou.js');
const scripts = [
    fs.existsSync(runtime) ? runtime : path.join(__dirname, 'runtime/xiaoyou.js'),
    path.join(__dirname, 'patrol-uniform.js'),
    path.join(__dirname, 'xiaoyou-player.js'),
];
const install = 'npm.cmd install --prefix ./LocalData/AssessmentAvatar --no-save --ignore-scripts playwright-core';

function pcm16(wav) {
    // FFmpeg may insert LIST/JUNK chunks. Do not assume a 44-byte header.
    if (wav.toString('ascii', 0, 4) !== 'RIFF' || wav.toString('ascii', 8, 12) !== 'WAVE')
        throw new Error('Expected a RIFF WAVE file');
    let fmt, data;
    for (let i = 12; i + 8 <= wav.length;) {
        const id = wav.toString('ascii', i, i + 4), size = wav.readUInt32LE(i + 4);
        i += 8;
        if (i + size > wav.length) throw new Error('Truncated WAV chunk');
        if (id === 'fmt ') fmt = wav.subarray(i, i + size);
        if (id === 'data') data = wav.subarray(i, i + size);
        i += size + size % 2;
    }
    if (!fmt || fmt.length < 16 || fmt.readUInt16LE(0) !== 1 || fmt.readUInt16LE(14) !== 16)
        throw new Error('Expected uncompressed PCM16 WAV');
    const channels = fmt.readUInt16LE(2), rate = fmt.readUInt32LE(4);
    if (![1, 2].includes(channels) || !rate || !data?.length || data.length % (2 * channels))
        throw new Error('Expected complete mono or stereo narration');
    return {data, channels, rate, duration: data.length / (2 * channels * rate)};
}

function mouthCues(audio, count, fps) {
    // Index audio in absolute samples, so fractional frame periods never drift.
    // RMS across channels also works with out-of-phase stereo.
    const {data, channels, rate} = audio;
    const measurements = Array.from({length: count}, (_, i) => {
        const start = Math.floor(i * rate / fps) * channels * 2;
        const end = Math.min(data.length, Math.floor((i + 1) * rate / fps) * channels * 2);
        const stride = channels * 2;
        let sum = 0, difference = 0;
        for (let j = start; j < end; j += 2) {
            const sample = data.readInt16LE(j);
            sum += sample ** 2;
            if (j >= start + stride) difference += (sample - data.readInt16LE(j - stride)) ** 2;
        }
        const rms = end > start ? Math.sqrt(2 * sum / (end - start)) / 32768 : 0;
        return {sum, difference, rms};
    });
    // Allow for the gain change in mono-to-stereo downmixes.
    const active = measurements.map(m => m.rms).filter(r => r > .008).sort((a, b) => a - b);
    const gain = Math.min(2, Math.max(.5, .125 / (active[Math.floor(active.length * .9)] || 1)));
    return measurements.map((current, i) => {
        const prev = measurements[i - 1] || current, next = measurements[i + 1] || current;
        const energy = gain * (.72 * current.rms + .12 * prev.rms + .16 * next.rms);
        const level = energy < .008 ? 0 : energy < .035 ? 1 : energy < .10 ? 2 : 3;
        // First-difference energy estimates spectral brightness. Use it to vary
        // the medium aperture visually, without claiming phoneme recognition.
        const power = prev.sum + 3 * current.sum + next.sum;
        const diff = prev.difference + 3 * current.difference + next.difference;
        const brightness = rate * Math.sqrt(diff / (power || 1)) / (2 * Math.PI);
        let vowel = 'aa';
        if (level === 2 && brightness < 415) vowel = 'ou';
        if (level === 2 && brightness > 1250) vowel = 'ee';
        return {level, vowel};
    });
}

function posture(time, {level, vowel}) {
    // Breathing and slight turns alternate with short presenter nods.
    // Each gesture starts and ends facing the camera. A triangle-shaped blink
    // near a turn is sampled independently from the current mouth opening.
    const cycle = Math.floor(time / 4.2), t = time - cycle * 4.2;
    const turn = [1, -1, -1, 1, -1, 1, 1, -1][cycle % 8];
    const nod = cycle % 3 === 0 && t < 1;
    const start = cycle % 3 === 0 ? 1 : 0;
    const u = nod ? t : (t - start) / (4.2 - start);
    const intensity = Math.round(10 * Math.sin(Math.PI * u) ** 2);
    const blinkAt = start + (4.2 - start) * [.52, .38, .62, .48, .54][cycle % 5];
    const blink = Math.max(0, Math.round(2 - Math.abs(t - blinkAt) * 17));
    const side = nod || intensity === 0 ? 0 : turn;
    const key = [side + 1, intensity, blink, level, vowel].join('_');
    return {key, pose: {
        action: 'idle', actionT: intensity * .03, noLife: true, time: 0, dt: 0,
        headTurn: side * intensity * .36,
        headNod: (nod ? .72 : .10) * intensity,
        blink: blink / 2, vowel, mouth: [0, .32, .66, 1][level],
    }};
}

function playwright() {
    // Explicit local installation, Node's normal module search (including
    // NODE_PATH), or the Codex runtime supplied with some desktop installs.
    const bundled = path.join(os.homedir(), '.cache/codex-runtimes/codex-primary-runtime/dependencies/node');
    try {
        return require(require.resolve('playwright-core', {paths: [stage, __dirname, bundled]}));
    } catch {
        throw new Error('Missing playwright-core. From the project root run: ' + install);
    }
}

// Each distinct state is a real, independent render of the dressed VRM.
// Rendering a five-minute talk therefore takes hundreds, not thousands, of WebGL draws.
async function bake(missing, width, height) {
    const {chromium} = playwright();
    const browser = await chromium.launch(process.env.BROWSER ?
        {executablePath: process.env.BROWSER} : {channel: 'msedge'});
    try {
        const page = await browser.newPage({deviceScaleFactor: 1, serviceWorkers: 'block'});
        await page.route(/^https?:/, route => route.abort());
        const html = path.join(stage, 'alpha-' + process.pid + '.html');
        const tags = scripts.map(file => '<script src="' + pathToFileURL(file).href + '"></script>');
        fs.writeFileSync(html, '<meta charset="utf-8">' + tags.join(''), {flag: 'wx'});
        try {
            await page.goto(pathToFileURL(html).href);
        } finally {
            fs.unlinkSync(html);
        }
        await page.evaluate(async ({width, height}) => {
            const canvas = document.createElement('canvas');
            const avatar = await createXiaoyou(canvas, height);
            const output = document.createElement('canvas');
            output.width = width;
            output.height = height;
            const ctx = output.getContext('2d');
            window.drawPose = pose => {
                avatar.apply(pose);
                ctx.clearRect(0, 0, width, height);
                ctx.drawImage(canvas, Math.round((width - height) / 2), 0);
                return output.toDataURL('image/png').split(',')[1];
            };
        }, {width, height});
        for (const {file, pose} of missing) {
            const png = Buffer.from(await page.evaluate(p => window.drawPose(p), pose), 'base64');
            const tmp = file + '.' + process.pid + '.tmp';
            fs.writeFileSync(tmp, png);
            fs.renameSync(tmp, file);
        }
    } finally {
        await browser.close();
    }
}

function cacheFor(width, height) {
    const hash = createHash('sha256');
    for (const file of [...scripts, __filename]) hash.update(fs.readFileSync(file));
    return path.join(stage, 'poses', width + 'x' + height + '-' + hash.digest('hex').slice(0, 20));
}

async function render(args) {
    const out = path.resolve(args['out-dir']);
    if (fs.existsSync(out)) throw new Error('Output directory already exists: ' + out);
    const wav = fs.readFileSync(args.wav), audio = pcm16(wav);
    const width = Number(args.width), height = Number(args.height);
    const fps = Number(args.fps), offset = Number(args['time-offset']);
    const count = Number(args.frames ?? Math.ceil(audio.duration * fps));
    const duration = Number(args.duration ?? count / fps);
    if (![width, height].every(n => Number.isInteger(n) && n >= 32 && n <= 2048))
        throw new Error('Expected width and height in [32, 2048]');
    if (!(fps >= 1 && fps <= 60 && Number.isFinite(offset) && offset >= 0 &&
            Number.isSafeInteger(count) && count > 0 && Math.abs(duration - count / fps) < 1e-5 &&
            Math.abs(audio.duration - duration) <= 1 / fps + 1 / audio.rate))
        throw new Error('WAV length, frame count, fps or duration mismatch');
    const cache = cacheFor(width, height);
    fs.mkdirSync(cache, {recursive: true});
    const poses = new Map();
    const frames = mouthCues(audio, count, fps).map((cue, i) => {
        const {key, pose} = posture(offset + (i + .5) / fps, cue);
        const file = path.join(cache, key + '.png');
        if (!poses.has(key)) poses.set(key, {pose, file});
        return {png: 'poses/' + key + '.png', mouth: cue.level, vowel: cue.vowel, blink: pose.blink};
    });
    const missing = [...poses.values()].filter(({file}) => !fs.existsSync(file));
    if (missing.length) await bake(missing, width, height);
    fs.mkdirSync(path.dirname(out), {recursive: true});
    fs.mkdirSync(out);
    fs.mkdirSync(path.join(out, 'poses'));
    for (const [key, {file}] of poses) {
        fs.copyFileSync(file, path.join(out, 'poses', key + '.png'));
    }
    if (!args['atlas-only']) {
        for (const [i, frame] of frames.entries()) {
            const source = path.join(out, frame.png);
            frame.png = 'frame_' + String(i).padStart(6, '0') + '.png';
            const target = path.join(out, frame.png);
            try {
                fs.linkSync(source, target);
            } catch (e) {
                if (!['EXDEV', 'EMLINK', 'ENOTSUP', 'EPERM', 'EINVAL'].includes(e.code)) throw e;
                fs.copyFileSync(source, target, fs.constants.COPYFILE_EXCL);
            }
        }
    }
    const manifest = {
        renderer: 'xiaoyou-patrol-vrm', is_mock: false, width, height, fps, duration_seconds: duration,
        wav_sha256: createHash('sha256').update(wav).digest('hex'),
        time_offset: offset, pose_count: poses.size, frames,
    };
    fs.writeFileSync(path.join(out, 'manifest.json'), JSON.stringify(manifest), {flag: 'wx'});
    console.log(JSON.stringify({frames: count, poses: poses.size, rendered: missing.length, out}));
}

if (require.main === module) {
    const {values} = parseArgs({options: {
        wav: {type: 'string'}, 'out-dir': {type: 'string'}, fps: {type: 'string', default: '30'},
        width: {type: 'string', default: '300'}, height: {type: 'string', default: '300'},
        frames: {type: 'string'}, duration: {type: 'string'}, 'time-offset': {type: 'string', default: '0'},
        'atlas-only': {type: 'boolean'}, help: {type: 'boolean'},
    }});
    if (values.help || !values.wav || !values['out-dir']) {
        console.log('node tools/avatar/render-alpha.cjs --wav narration.wav --out-dir NEW_FOLDER ' +
            '[--fps 30 --width 300 --height 300 --frames N --duration SECONDS --time-offset SECONDS --atlas-only]');
        console.log('Use --atlas-only for manifest.json + unique transparent poses. Requires Node 18+, Edge and ' + install);
        if (!values.help) process.exitCode = 2;
    } else {
        render(values).catch(error => { console.error(error); process.exitCode = 1; });
    }
}

module.exports = {pcm16, mouthCues, posture};
