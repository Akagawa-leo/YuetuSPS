"""Standalone local player. Keep paths to evidence local and all source text inert."""
from __future__ import annotations

from base64 import b64encode
from hashlib import sha256
from html import escape
from pathlib import Path


def _text(value):
    return escape(str(value)) if value is not None else ""


def _clock(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f"{minutes:02}:{seconds:02}"


def _hash(content):
    return b64encode(sha256(content.encode("utf-8")).digest()).decode("ascii")


def _chapter(scene, i):
    title = _text(scene["title"])
    start = float(scene["start"])
    selected = ' aria-current="true"' if i == 1 else ""
    return (f'<button type="button" data-start="{start}"{selected}>'
            f'<span>{i:02}</span><strong>{title}</strong><time>{_clock(start)}</time></button>')


def _photo(row):
    if row.get("state") == "missing":
        return '<div class="blank">本趟未关联观测</div>'
    path = Path(row.get("photo") or "")
    # Only link to local still images. Do not make network shares or arbitrary
    # user-supplied URLs clickable, or copy an image from a neighbouring trip.
    if (not path.is_absolute() or path.as_posix().startswith("//") or
            path.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".avif"}):
        return '<div class="blank">本期原图不可用</div>'
    uri = _text(path.as_uri())
    label = _text(f"{row.get('day', '')} {row.get('location', '')} 巡检照片")
    return (f'<a class="photo" href="{uri}" target="_blank" rel="noopener noreferrer">'
            f'<img src="{uri}" loading="lazy" decoding="async" alt="{label}"></a>')


def _observation(row):
    seq = [row.get("task_id"), row.get("observation_id")]
    if row.get("captured_sec") is not None:
        seq.append(f'{row["captured_sec"]} 秒')
    source = " · ".join(_text(item) for item in seq if item)
    info = " · ".join(_text(row[k]) for k in ("location", "detail", "missing_reason") if row.get(k))
    return (f'<li><time>{_text(row["day"])}</time>{_photo(row)}'
            f'<b>{_text(row.get("value") or "未记录测值")}</b>'
            f'<div>{info}</div><small>{source}</small></li>')


def _case(case, reviewer, opened):
    rows = case["history"]
    review = case.get("review")
    badge = {"worsened": "复核确认恶化", "not_worsened": "复核未恶化"}.get(
        (review or {}).get("decision"), "待人工复核")
    selection = ' class="alert"' if review and review["decision"] == "worsened" else ""
    current = case.get("review_observation_id") or (rows[-1].get("observation_id") if rows else None)
    note = f'<p>档案 ID　{_text(case["archive_id"])}　/　当前观测 ID　{_text(current or "未关联")}</p>'
    if case.get("formal_conclusion"):
        source = {"ai_reviewed": "正式发布结论", "partial_fallback": "正式发布结论（部分采用规则）"}
        label = source.get(case.get("source"), "规则研判")
        note += f'<p><b>{label}</b>　{_text(case["formal_conclusion"])}</p>'
    if review:
        note += (f'<p><b>复核依据</b>　{_text(review["basis"])}'
                 f'　<span>{_text(reviewer)} · {_text(review["observation_id"])}</span></p>')
    return f"""<details{' open' if opened else ''}>
<summary><b>{_text(case['title'])}</b><span>{_text(case['archive_id'])}　/　{len(rows)} 条记录</span>
<strong{selection}>{badge}</strong></summary>
<div class="body"><p><b>测量对照</b>　{_text(case['conclusion'])}</p>{note}
<ol>{''.join(_observation(row) for row in rows)}</ol></div></details>"""


def _archive(brief, manifest):
    cases, pending = brief["cases"], brief["pending"]
    parts = []
    if manifest.get("sampled_scenes"):
        parts.append('<p class="alert">部分章节按时间抽帧播放，下方保留档案中每一期的记录。</p>')
    if brief.get("warnings"):
        warnings = "".join(f"<li>{_text(item)}</li>" for item in brief["warnings"])
        parts.append(f'<details><summary>资料核对提示</summary><ul>{warnings}</ul></details>')
    for i, case in enumerate(cases):
        parts.append(_case(case, brief.get("reviewer"), i == 0))
    if pending:
        parts.append(f"""<details{' open' if not cases else ''}>
<summary>待核观测 <span>{len(pending)} 条，未计入已建档病害</span></summary>
<div class="body"><ol>{''.join(_observation(row) for row in pending)}</ol></div></details>""")
    if not cases and not pending:
        parts.append("<p>本趟暂无关联观测，请核实采集范围和检测有效性。</p>")
    return "".join(parts)


def _stats(brief):
    n = brief["counts"]
    facts = [("裂缝", n["crack"], "处已建档"), ("渗水", n["water"], "处已建档"),
             ("人工确认恶化", n["worsened"], f'已复核 {n["reviewed"]} 处'),
             ("测值增加", n["raw_increase"], f'可比较 {n["comparable"]} 处')]
    return "".join(f'<div><dt>{label}</dt><dd>{_text(value) if value is not None else "待核"}'
                   f'<small>{_text(note)}</small></dd></div>' for label, value, note in facts)


def write_page(path: Path, brief: dict, scenes: list, manifest: dict) -> None:
    """Write alongside inspection_report.mp4 before the bundle is published."""
    sample = bool(brief.get("sample") or manifest.get("sample"))
    notice = ("模拟样例 · 非真实巡检结论" if sample else
              scenes[0].get("disclosure") or "仿真巡检档案 · 非现场安全评估")
    date, task = _text(brief["day"]), _text(brief["task_id"])
    chapters = "".join(_chapter(s, i) for i, s in enumerate(scenes, 1))
    # At phone widths, native controls cover most of the burned-in subtitle.
    cues = "".join(f'<span hidden data-at="{float(cue["start"])}" data-to="{float(cue["end"])}">'
                   f'{_text(cue["text"])}</span>' for scene in scenes for cue in scene.get("captions", []))
    duration = _clock(manifest.get("duration_seconds") or scenes[-1]["end"])
    html = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src file:; media-src file: 'self';
script-src 'sha256-{_hash(_PLAYER)}'; style-src 'sha256-{_hash(_STYLES)}'; base-uri 'none'; form-action 'none'">
<title>{date} · 隧道巡检研判回放 · {task}</title>
<style>{_STYLES}</style></head>
<body><header><div class="wrap">
<h1><svg viewBox="0 0 54 54" aria-hidden="true">
<path d="M3 42V26a24 24 0 0 1 48 0v16M13 42V26a14 14 0 0 1 28 0v16M18 52l7-16h4l7 16"/>
</svg>隧道巡检 <span>研判回放</span></h1>
<strong class="disclosure{' alert' if sample else ''}">{_text(notice)}</strong>
<div class="task">{date}　/　{task}</div></div></header>
<main class="wrap">
<div class="player"><section aria-label="小优巡检播报">
<video playsinline controls preload="auto" src="inspection_report.mp4" aria-label="本次巡检研判视频"></video>
<div id="cues">{cues}</div>
<p id="error" hidden>未能播放，请确认同目录有完整的 <a href="inspection_report.mp4">inspection_report.mp4</a>。</p>
</section>
<aside><nav aria-label="视频章节"><h2>播报章节 <small>{len(scenes)} 节　/　{duration}</small></h2>
<div id="chapters">{chapters}</div></nav></aside></div>
<dl>{_stats(brief)}</dl>
<div class="context"><p>{_text(brief.get("count_basis"))} {_text(brief.get("trend_limit"))}</p>
<a href="#archive">查阅档案 ↓</a></div>
<section id="archive"><h2>巡检档案 <small>已建档 {len(brief['cases'])} 处　/　待核 {len(brief['pending'])} 条</small></h2>
<p>按巡检先后展示观测。点开照片可查看本机原图。</p>
{_archive(brief, manifest)}</section></main>
<script>{_PLAYER}</script></body></html>"""
    Path(path).write_text(html, encoding="utf-8")


_PLAYER = """
const player = document.querySelector('video');
const rail = document.getElementById('chapters');
const chapters = Array.from(rail.children);
const lines = Array.from(document.getElementById('cues').children);
let current = chapters[0];
let caption;
function update() {
  // Chromium rounds exact PCM cue timestamps down to whole microseconds on seek.
  const time = player.currentTime + 1e-6;
  const line = lines.find(el => +el.dataset.at <= time && time < +el.dataset.to);
  if (line !== caption) {
    if (caption) caption.hidden = true;
    if (line) line.hidden = false;
    caption = line;
  }
  let active = chapters[0];
  for (const item of chapters) {
    if (+item.dataset.start > time) break;
    active = item;
  }
  if (current === active) return;
  current.removeAttribute('aria-current');
  current = active;
  current.setAttribute('aria-current', 'true');
  const bounds = rail.getBoundingClientRect(), rect = current.getBoundingClientRect();
  if (rect.top < bounds.top || rect.bottom > bounds.bottom)
    rail.scrollTop += rect.top - bounds.top - (bounds.height - rect.height)/2;
}
for (const item of chapters) item.addEventListener('click', () => {
  player.currentTime = +item.dataset.start;
  update();
  player.play().catch(() => {});
});
for (const event of ['timeupdate', 'seeked', 'loadedmetadata']) player.addEventListener(event, update);
update();
const showError = () => {document.getElementById('error').hidden = false};
player.addEventListener('error', showError);
if (player.error) showError();
for (const image of document.images) {
  const missing = () => {
    const link = image.parentElement;
    if (!link) return;
    const box = document.createElement('div');
    box.className = 'blank';
    box.textContent = '本机无法打开原图';
    link.replaceWith(box);
  };
  image.addEventListener('error', missing, {once:true});
  if (image.complete && !image.naturalWidth) missing();
}
"""


_STYLES = """
:root{color-scheme:dark;--paper:#f5fbff;--sub:#b5cbd7;--mint:#64e8d9;--rule:#284358}
*{box-sizing:border-box}
body{margin:0;background:#071929;color:var(--paper);font:16px/1.55 "Microsoft YaHei","PingFang SC",sans-serif;
  font-variant-numeric:tabular-nums;overflow-wrap:anywhere}
.wrap{width:94%;max-width:min(1680px,calc(177svh + 120px));margin:auto}
header{border-bottom:1px solid var(--rule)}
header .wrap,h1,h2,.context,summary,dd{display:flex;align-items:center;gap:16px}
header .wrap{min-height:72px;flex-wrap:wrap;gap:8px 24px;padding:12px 0}
h1,h2,dl,dd,p{margin:0}h1{font-size:22px}h1 span{font-size:18px;font-weight:400}
svg{width:34px;height:34px;stroke:var(--mint);fill:none;stroke-width:4}
strong,a,b{color:var(--mint)}a{text-decoration:none}a:hover{text-decoration:underline}
.task{margin-left:auto}.task,p,small,span,li{color:var(--sub)}
.disclosure,.task,small,.context{font-size:14px;font-weight:400}
.alert{color:#ffc26f}.player{display:grid;grid-template-columns:1fr clamp(264px,22vw,342px);gap:24px;margin:24px 0}
video{display:block;width:100%;aspect-ratio:16/9;background:#04111d}
#cues{display:none}
aside{position:relative}nav{position:absolute;inset:0;display:flex;flex-direction:column}
h2{font-size:20px;justify-content:space-between}
nav h2{padding:0 6px 14px;border-bottom:1px solid var(--rule)}
#chapters{display:flex;flex-direction:column;overflow:auto;scrollbar-width:thin;scrollbar-color:var(--rule) transparent}
button{display:flex;align-items:center;gap:14px;text-align:left;cursor:pointer;font:inherit;background:none;
  border:0;border-bottom:1px solid var(--rule);padding:clamp(12px,1.8vh,21px) 12px;line-height:1.5}
button strong{color:var(--paper);font-weight:500}
button span,button time{color:var(--sub);font-size:14px}button time{margin-left:auto}
button:hover,summary:hover{background:#102c3d}
button[aria-current]{background:#123945;box-shadow:inset 4px 0 var(--mint)}
button[aria-current] *{color:var(--mint)}
:focus-visible{outline:2px solid var(--mint);outline-offset:-2px}
dl{display:grid;grid-template-columns:repeat(4,1fr);border-top:1px solid var(--rule);padding:22px 0}
dl div+div{border-left:1px solid var(--rule);padding-left:10%}
dt{color:var(--sub)}dd{font-size:clamp(25px,2.4vw,38px);font-weight:bold;gap:12px;align-items:baseline}
dl div:nth-child(2) dd{color:var(--mint)}dl div:nth-child(3) dd{color:#ffc26f}
.context{justify-content:space-between}.context a{white-space:nowrap}
#archive{margin:40px auto;padding:24px 0;border-top:1px solid var(--rule)}
#archive p{margin:8px 0 18px;font-size:15px}
details{background:#0b2235;margin:12px 0}
summary{position:relative;cursor:pointer;padding:18px 22px 18px 46px;flex-wrap:wrap;gap:6px 18px}
summary::before{position:absolute;left:19px;content:'›';font:24px sans-serif;color:var(--mint)}
details[open]>summary::before{transform:rotate(90deg)}
summary strong{margin-left:auto;font-size:15px}summary b{color:var(--paper);font-size:18px}
.body,ul{padding:0 22px 18px}ul{margin:0 22px}
ol{margin:0;padding:0;list-style:none;display:grid;grid-template-columns:repeat(auto-fill,minmax(min(100%,245px),1fr));gap:22px}
li{font-size:14px}li b{display:block;color:var(--paper);font-size:16px;margin-bottom:4px}
li time{display:block;border-top:1px solid var(--rule);padding-top:10px;color:var(--mint)}
.photo,.blank{display:grid;place-items:center;aspect-ratio:16/9;background:#061726;margin:8px 0 12px}
img{display:block;width:100%;height:100%;object-fit:contain;min-height:0;min-width:0}
.photo:hover{outline:2px solid var(--mint)}
li small{display:block;font-size:12px;margin-top:4px}
@media(max-width:900px){
  .wrap{max-width:none}.player{grid-template-columns:1fr;gap:18px;margin:16px 0}
  nav{position:static}#chapters{display:grid;grid-template-columns:1fr 1fr;max-height:210px}
  header .wrap{gap:8px 14px}.task{margin-left:0}nav h2{padding:0 0 10px}
  button{font-size:15px;gap:8px}
}
@media(max-width:680px),(min-width:901px) and (max-width:1020px){
  #cues:not(:empty){display:block;min-height:4em;padding:8px 10px;text-align:center;background:#123945}
  #cues span{color:var(--paper)}
}
@media(max-width:600px){
  h1{width:100%}h2,summary b{font-size:17px}small,.task,.disclosure{font-size:13px}
  dl{grid-template-columns:1fr 1fr;row-gap:16px}dl div:nth-child(3){border:0;padding:0}
  #chapters{display:flex;max-height:196px}.context{display:block}.context a{display:block;margin-top:10px}
  #archive{margin-top:22px}summary strong{margin-left:0}.body{padding:0 14px 14px}
}
"""
