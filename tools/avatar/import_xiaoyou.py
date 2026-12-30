"""Prepare a private, offline copy of the supplied Xiaoyou presenter for this machine."""
import argparse
import base64
import hashlib
import json
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEST = HERE.parents[1] / "LocalData" / "AssessmentAvatar"
COURSE = "aijiaoxue-android/app/src/main/assets/xiaoyou-course/"
# Only the reviewed renderer, its static imports and the original VRM. Do not extract
# the rest of the app, Android bridge, recordings, credentials or backend scripts.
MODULES = {
    "xiaoyou-avatar": "app/avatar.js",
    "three": "assets/vendor/three.module.js",
    "three-core": "assets/vendor/three.core.js",
    "@pixiv/three-vrm": "assets/vendor/three-vrm.module.min.js",
    "three/addons/loaders/GLTFLoader.js": "assets/vendor/jsm/loaders/GLTFLoader.js",
    "three-buffer-utils": "assets/vendor/jsm/utils/BufferGeometryUtils.js",
}
FILES = ("app/actions.js", *MODULES.values(), "assets/xiaoyou.vrm")
# These modules run in a browser. Reject unknown code and check the model credit
# before publishing a new import format.
DIGEST = "4e9998c05c67b49db10593d02b009c77436b974c6746ae67cd3515337cfe29e8"


def read_bundle(archive):
    with zipfile.ZipFile(archive) as z:
        roots = [n[:-len(FILES[0])] for n in z.namelist() if n.endswith(COURSE + FILES[0])]
        if len(roots) != 1:
            raise ValueError("Expected the feature-digital-human ZIP with xiaoyou-course.")
        entries = [z.getinfo(roots[0] + name) for name in FILES]
        if sum(info.file_size for info in entries) > 24 * 1024**2:
            raise ValueError("Unexpected size for the Xiaoyou files.")
        data = {name: z.read(info) for name, info in zip(FILES, entries)}
    digest = hashlib.sha256()
    for payload in data.values():
        digest.update(payload)
    if digest.hexdigest() != DIGEST:
        raise ValueError("Unknown renderer or model version. Review sources and author credit first.")
    return data


def make_script(data):
    # Blob modules allow normal file:// playback without a server or file access flags.
    modules = {key: data[name].decode("utf-8-sig") for key, name in MODULES.items()}
    modules["three"] = modules["three"].replace("./three.core.js", "three-core")
    loader = "three/addons/loaders/GLTFLoader.js"
    modules[loader] = modules[loader].replace("../utils/BufferGeometryUtils.js", "three-buffer-utils")
    model = base64.b64encode(data[FILES[-1]]).decode("ascii")
    actions = data[FILES[0]].decode("utf-8-sig")
    return (f"(() => {{\n{actions}\n}})();\n"
            f"window.xiaoyouModules = {json.dumps(modules, ensure_ascii=False)};\n"
            f"window.xiaoyouModel = '{model}';\n")


def install(archive):
    data = read_bundle(archive)
    node = shutil.which("node")
    if not node:
        raise RuntimeError("One-time import requires Node.js and playwright-core (docs/assessment-voice.md).")
    DEST.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DEST) as work:
        stage = Path(work)
        script = stage / "xiaoyou.js"
        script.write_text(make_script(data), encoding="utf-8")
        subprocess.run([node, str(HERE / "render_xiaoyou.cjs"), str(stage)], check=True, timeout=120)
        # Preserve the previous working presenter on bad archives or render failures.
        (stage / "xiaoyou.png").replace(DEST / "xiaoyou.png")
        (stage / "xiaoyou-patrol.png").replace(DEST / "xiaoyou-patrol.png")
        script.replace(DEST / "xiaoyou.js")
    print("Imported Xiaoyou (VRM 5 v2, author 2b) for local use. Do not redistribute.")
    print(DEST)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("zip", type=Path, help="YouJiaoXue-Team-feature-digital-human.zip")
    try:
        install(parser.parse_args().zip)
    except (OSError, RuntimeError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
        parser.exit(1, f"Xiaoyou import failed: {e}\n")
