// node --test Tests/Inspection/test_avatar_alpha.cjs
// Set YUETU_TEST_AVATAR=1 to also exercise Edge + the bundled VRM.
'use strict';
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const {spawnSync} = require('node:child_process');
const {createHash} = require('node:crypto');
const script = require.resolve('../../tools/avatar/render-alpha.cjs');
const {pcm16, mouthCues, posture} = require(script);

// Quiet / voiced / quiet. Opposite stereo phase prevents a naive downmix
// from passing. Include an odd-sized metadata chunk with its alignment byte.
function sample(seconds, channels = 2, rate = 22050) {
    const data = Buffer.alloc(54 + rate * seconds * channels * 2);
    data.write('RIFF', 0);
    data.writeUInt32LE(data.length - 8, 4);
    data.write('WAVEfmt ', 8);
    data.writeUInt32LE(16, 16);
    data.writeUInt16LE(1, 20);
    data.writeUInt16LE(channels, 22);
    data.writeUInt32LE(rate, 24);
    data.writeUInt32LE(rate * channels * 2, 28);
    data.writeUInt16LE(channels * 2, 32);
    data.writeUInt16LE(16, 34);
    data.write('JUNK', 36);
    data.writeUInt32LE(1, 40);
    data.write('data', 46);
    data.writeUInt32LE(data.length - 54, 50);
    for (let i = rate; i < (seconds - 1) * rate; i++) {
        const value = Math.round(5200 * Math.sin(i * 2 * Math.PI * 510 / rate));
        data.writeInt16LE(value, 54 + i * channels * 2);
        if (channels === 2) data.writeInt16LE(-value, 56 + i * channels * 2);
    }
    return data;
}

test('PCM16 narration drives the mouth in sync across mono and stereo', () => {
    const cues = mouthCues(pcm16(sample(4)), 96, 24);
    assert.deepEqual(cues, mouthCues(pcm16(sample(4, 1)), 96, 24));
    assert.ok(cues.slice(0, 23).every(c => c.level === 0));
    assert.ok(cues.slice(25, 71).every(c => c.level > 0));
    assert.ok(cues.slice(73).every(c => c.level === 0));
    assert.throws(() => pcm16(sample(4).subarray(0, 56)), /Truncated/);
});

test('five-minute render retains blinks, motion and accurate final silence', () => {
    const cues = mouthCues(pcm16(sample(300, 1, 8000)), 9000, 30);
    assert.ok(cues[8968].level > 0);
    assert.equal(cues[8971].level, 0);
    const poses = cues.map((cue, i) => posture((i + .5) / 30, cue));
    assert.ok(poses.some(({pose}) => pose.blink === 1));
    assert.ok(poses.some(({pose}) => pose.headNod > 5));
    assert.ok(poses.some(({pose}) => pose.headTurn < -2));
    assert.ok(poses.some(({pose}) => pose.headTurn > 2));
    assert.ok(new Set(poses.map(p => p.key)).size < 300);
});

test('same WAV drives the real local VRM and both output modes', {
    skip: process.env.YUETU_TEST_AVATAR !== '1',
}, () => {
    const root = path.resolve(__dirname, '../../LocalData');
    fs.mkdirSync(root, {recursive: true});
    const temp = fs.mkdtempSync(path.join(root, 'alpha-check-'));
    try {
        const wav = path.join(temp, '中文旁白.wav');
        const bytes = sample(4);
        fs.writeFileSync(wav, bytes);
        const run = (...args) => spawnSync(process.execPath,
            [script, '--wav', wav, '--fps', '24', '--width', '192', '--height', '224', ...args],
            {encoding: 'utf8', timeout: 120000, windowsHide: true});
        const read = folder => JSON.parse(fs.readFileSync(path.join(folder, 'manifest.json'), 'utf8'));
        const atlas = path.join(temp, '图库'), frames = path.join(temp, '序列');
        const first = run('--out-dir', atlas, '--atlas-only');
        assert.equal(first.status, 0, first.stderr);
        const second = run('--out-dir', frames);
        assert.equal(second.status, 0, second.stderr);
        assert.equal(JSON.parse(second.stdout).rendered, 0);
        assert.notEqual(run('--out-dir', frames).status, 0);
        assert.notEqual(run('--out-dir', path.join(temp, 'bad'), '--frames', '10').status, 0);
        const a = read(atlas), b = read(frames);
        assert.equal(a.frames.length, 96);
        assert.equal(b.frames.length, 96);
        assert.equal(a.wav_sha256, createHash('sha256').update(bytes).digest('hex'));
        assert.deepEqual(fs.readFileSync(wav), bytes);
        for (let i = 0; i < a.frames.length; i++) {
            const png = fs.readFileSync(path.join(atlas, a.frames[i].png));
            assert.equal(png.readUInt32BE(16), 192);
            assert.equal(png.readUInt32BE(20), 224);
            assert.equal(png[25], 6); // Truecolor with alpha.
            assert.deepEqual(png, fs.readFileSync(path.join(frames, b.frames[i].png)));
        }
    } finally {
        fs.rmSync(temp, {recursive: true, force: true});
    }
});
