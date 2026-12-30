"""Launch only the isolated Windows Unity batch project, never the live patrol."""
import os
from pathlib import Path
import re
import shutil
import subprocess

from .contracts import atomic_json, file_sha256, read_json, require
from .render import windows_path

ROOT = Path(__file__).resolve().parents[1]
MOTION = {'wall_reveal':'slow_push_in','wall_orbit':'slight_orbit'}


def native_path(value):
    if os.name != 'nt' and re.match(r'^[a-zA-Z]:[\\/]', value):
        return Path('/mnt') / value[0].lower() / value[3:].replace('\\','/')
    return Path(value)


def capture_unity(executable, request_path, out):
    unity = native_path(executable).resolve(strict=True)
    scratch = ROOT/'LocalData'/'Video'/'UnityPrototype'
    scripts = scratch/'Assets'/'Editor'
    scripts.mkdir(parents=True, exist_ok=True)
    settings = scratch/'ProjectSettings'
    settings.mkdir(exist_ok=True)
    packages = scratch/'Packages'
    packages.mkdir(exist_ok=True)
    manifest = packages/'manifest.json'
    if not manifest.exists():
        atomic_json(manifest,{'dependencies':{'com.unity.modules.jsonserialize':'1.0.0','com.unity.modules.physics':'1.0.0','com.unity.modules.imageconversion':'1.0.0'}})
    shutil.copyfile(ROOT/'ProjectSettings'/'ProjectVersion.txt',settings/'ProjectVersion.txt')
    shutil.copyfile(ROOT/'Assets'/'Editor'/'VideoIllustrationBatch.cs',scripts/'VideoIllustrationBatch.cs')
    wanted=read_json(request_path)
    dest=out/'unity_capture'
    dest.mkdir(exist_ok=True)
    request=atomic_json(dest/'request.json',{**wanted,'motion_style':MOTION[wanted['motion_style']], 'position':[wanted['position'][k] for k in ('x','y','z')]})
    cmd=[str(unity),'-batchmode','-quit','-projectPath',windows_path(scratch),'-executeMethod','VideoIllustrationBatch.Run','--request',windows_path(request),'--out',windows_path(dest),'-logFile',windows_path(dest/'unity.log')]
    try:
        done=subprocess.run(cmd,timeout=180)
    except subprocess.TimeoutExpired as exc:
        raise ValueError('unity_capture_timeout') from exc
    require(done.returncode==0,'unity_capture_failed',str(done.returncode))
    result=read_json(dest/'result.json')
    sent=read_json(request)
    require(result['request_hash']==file_sha256(request) and all(result.get(k)==sent[k] for k in ('shot_id','observation_id','target_ref','sim_time','wall','motion_style')),'unity_capture_request_mismatch')
    require(result.get('status')=='complete' and result.get('mp4_status')=='encoded' and result.get('source_kind')=='unity_illustration' and result.get('restored_archive_state') is False,'unity_capture_unavailable')
    path=native_path(result['mp4_path']).resolve(strict=True)
    require(path.is_relative_to(dest.resolve()),'unity_capture_path_escape')
    return {**wanted,'source_kind':result['source_kind'],'file_path':str(path),'hash':result['mp4_hash'],'asset_id':result['selected_candidate_id']}
