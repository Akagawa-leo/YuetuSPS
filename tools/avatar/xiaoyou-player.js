// Adapt the local YouJiaoXue renderer to an offline assessment. No Android bridge.
async function createXiaoyou(canvas, size) {
    const outfit = typeof fitPatrolUniform === 'function' ? fitPatrolUniform : null;
    const urls = [];
    function blobUrl(data, type) {
        const url = URL.createObjectURL(new Blob([data], {type}));
        urls.push(url);
        return url;
    }
    try {
        const imports = {};
        for (let [name, source] of Object.entries(window.xiaoyouModules)) {
            // The pinned renderer keeps its humanoid private. Add a scene-ready
            // callback to its in-memory module, leaving the local bundle intact.
            if (outfit && name === 'xiaoyou-avatar') {
                const ready = 'scene.add(vrm.scene);';
                if (!source.includes(ready)) throw new Error('Incompatible avatar renderer');
                source = source.replace(ready, ready + ' opts.outfit(THREE, vrm.humanoid);');
            }
            imports[name] = blobUrl(source, 'text/javascript');
        }
        const map = document.createElement('script');
        map.type = 'importmap';
        map.textContent = JSON.stringify({imports});
        document.head.appendChild(map);
        const {createAvatar} = await import('xiaoyou-avatar');
        const bytes = atob(window.xiaoyouModel);
        const vrm = new Uint8Array(bytes.length);
        for (let i = 0; i < bytes.length; i++) vrm[i] = bytes.charCodeAt(i);
        const avatar = createAvatar(canvas, {
            width: size, height: size, shiftX: 0, mocap: false, outfit,
            modelUrl: blobUrl(vrm, 'model/gltf-binary')
        });
        await avatar.ready;
        if (outfit) avatar.setCamera(1.245, 1.374, 32, 0);
        else avatar.setCamera(1.09, 1.413, 32, 0);
        return avatar;
    } finally {
        for (const url of urls) URL.revokeObjectURL(url);
        delete window.xiaoyouModel;
        delete window.xiaoyouModules;
    }
}

function xiaoyouPose(level, time, dt, speaking, position, duration) {
    // Keep deliberate gestures separate from the automatic blinking and breathing.
    let action = 'idle', actionT;
    if (speaking && position < 1.4) {
        action = 'nod';
        actionT = position / 1.4;
    } else if (speaking && position > 3 && duration - position < 3.5 && duration - position > 2.1) {
        action = 'nod';
        actionT = (3.5 - duration + position) / 1.4;
    }
    return {action, actionT, time, dt, vowel: 'aa', mouth: [0, 0.32, 0.66, 1][level]};
}
