"""Turn a task's archived evidence into a Chinese news programme.

Only controlled phrases and recorded numeric values enter the speech engine.
Review notes and unrestricted model text stay in the evidence bundle.
"""
from __future__ import annotations

from datetime import date

METRICS = {"length": ("可见长度", "毫米"), "width": ("宽度", "毫米"), "area": ("面积", "平方厘米")}


def _date(day):
    d = date.fromisoformat(day)
    return f"{d.month}月{d.day}日"


def _photo(row, label=None):
    return {"path": row["photo"], "date": row["day"], "label": label or row["value"],
            "note": row["value"] if label else row["detail"], "observation_id": row["observation_id"]}


def _pair(case):
    history = case["history"]
    rows = {r["observation_id"]: r for r in history if r["observation_id"]}
    old = rows.get(case.get("baseline_observation_id"))
    if old is None:
        old = next((r for r in reversed(history) if r["day"] == case["baseline_day"]
                    and r["observation_id"]), None)
    return old, rows.get(case.get("review_observation_id"), history[-1])


def _delta(case):
    name, unit = METRICS[case["metric"]]
    delta = case["raw_delta"]
    if delta == 0:
        return f"两期记录的{name}数值相同"
    amount = f"{abs(delta):.6f}".rstrip("0").rstrip(".")
    return f"{name}读数比对照期{'多' if delta > 0 else '少'}{amount}{unit}"


def _case_scenes(add, case, index):
    history = case["history"]
    start = history[0]
    old, current = _pair(case)
    label, location = case["label"], case["location"]
    kicker = f"重点追踪  /  0{index}"
    lines = [f"{'先来看' if index == 1 else '接着看'}{location}的这处{label}。"]
    if old:
        lines.append(f"请对照{_date(old['day'])}和本次的记录。")
    if current["photo"] is None or (old and not old["photo"]):
        lines.append("这里的原图有缺失，需要调取原始文件或补拍。")
    lines.append(f"本次观测，{current['value']}。")
    if case["comparable"]:
        lines.append(_delta(case) + "。")
    elif old:
        lines.append("目前还缺少可比的测量依据。")
    elif case["status"] == "new":
        lines.append("这处病害在本次建档，首次记录将作为复查的起点。")
    else:
        lines.append("当前没有找到能与本次观测配对的历史档案。")
    if case["review"]:
        verdict = "人工复核确认恶化" if case["status"] == "worsened" else "人工复核判定未恶化"
        lines.append(f"经人工复核，这处{label}{'已确认恶化' if case['status']=='worsened' else '未发现恶化'}。")
    else:
        verdict = case["conclusion"]
        lines.append("单凭这组记录，还不能断定病害是否恶化。")
    pair = [_photo(old, "对照期"), _photo(current, "本次巡检")] if old else [_photo(current)]
    add("case", case["title"], kicker, "同一档案  /  两期对照" if old else "本次观测  /  建立复查基线",
        lines, [verdict], pair)
    if len(history) > 1:
        missing = sum(r["state"] == "missing" for r in history)
        partial = sum(r["coverage"] == "partial" for r in history)
        lines = [f"我们从{_date(start['day'])}开始，回看这处{label}的历次记录。",
                 f"第一次观测时，{start['value']}。"]
        # Anchor each photo to its own sentence on short histories.
        cues = [0]
        if len(history) <= 5:
            for row in history[1:]:
                cues.append(len(lines))
                lines.append(f"{_date(row['day'])}，{row['value']}。")
        else:
            mid = history[len(history)//2]
            if mid["observation_id"]:
                lines.append(f"到了{_date(mid['day'])}，记录显示，{mid['value']}。")
        if missing:
            lines.append(f"中间有{missing}趟没有关联记录，不能据此推断病害消失。")
        if partial:
            lines.append(f"其中有{partial}次只拍到了部分区域。")
        if label == "裂缝":
            point = "对齐两端及周边参照物，区分取景差异与裂缝变化"
            lines += ["对照照片时，先找到裂缝两端附近的固定参照物。",
                      "如果某次取景切掉了末端，可见长度就会偏短。",
                      "复查时，还要在相同位置测量宽度，逐次记录。"]
        elif label == "渗水":
            point = "沿固定参照物核对湿润边界，单独记录滴水和流水"
            lines += ["请留意湿润边界和附近接缝的相对位置。",
                      "光照和反光都会影响照片上可见的范围。",
                      "面积读数也不能直接反映出水量。" if current["area_cm2"] is not None
                      else "目前没有面积测量值，下一次需要补测。"]
        else:
            point = "先核对同一部位，再结合原图复查病害类别"
            lines += ["请把相邻的固定参照物对齐，核查是否属于同一部位。"]
        scene = add("timeline", case["label_id"] + "的历次观测", "时间回放",
            f"{start['day']} 至 {history[-1]['day']}  /  {len(history)} 个状态", lines,
            [point], [_photo(r) for r in history])
        if len(cues) == len(history):
            scene["screen_lines"] = cues
    else:
        lines = ["接下来要解决的是，下一趟如何准确找到同一处位置。",
                 "建议保留包含周围接缝的全景，再补一张带尺度的近照。",
                 "记录拍摄方向和距离，让后续照片能和今天的画面对应。"]
        if label == "裂缝":
            lines += ["对这处裂缝，要分别记录两端的位置和宽度测点。",
                      "末端超出画面时，请补拍相邻区域，并保留重叠部分。"]
        elif label == "渗水":
            lines += ["对这处渗水，要记录湿润边界和出水的具体位置。",
                      "复拍时同时注明湿润、滴水或流水等实际状态。"]
        add("advice", case["label_id"] + "的复拍要点", kicker, "首次对照准备", lines,
            ["保留位置和周边参照物", "同机位复拍全景，补充带尺度的近照", "记录测点和拍摄范围，便于逐期复核"])


def _checks(add, brief):
    """A short or empty patrol needs a coverage review, never borrowed examples."""
    n = brief["counts"]
    lines = [f"这趟巡检有{brief['stops']}个停车记录，任务确认数为{brief['confirmed']}。",
             "这两个数字可以用来核对归档是否完整。"]
    if n["pending"]:
        lines.append(f"还有{n['pending']}条观测等待确认归属，需要先核对位置。")
    if n["not_seen"]:
        lines.append(f"以往的档案中，有{n['not_seen']}处这次没有关联记录。")
    if n["missing_photos"]:
        lines.append(f"有{n['missing_photos']}条观测缺少可用的原图。")
    lines += ["建议按去程和返程依次核对，检查左右两侧的记录能否对应。",
              "发现某一段没有画面时，先查采集和保存记录，再决定补巡范围。"]
    add("verdict", "核对本次巡检的覆盖范围", "档案核查", "按行程核对停车、观测和照片", lines,
        [f"停车记录 {brief['stops']} 个  /  任务确认数 {brief['confirmed']}",
         f"待归属 {n['pending']} 条  /  原图不可用 {n['missing_photos']} 条",
         f"历史档案本趟未关联 {n['not_seen']} 处", "按行进方向核对相机覆盖，标出需要补巡的区段"])
    if not n["total"]:
        add("advice", "如何复核空白记录", "重点核查", "从采集到保存，逐段核查", [
            "这趟没有可以展开的病害档案，我们先把可能遗漏的环节逐一核清。",
            "第一步，从起点、折返点和终点取出原始画面。",
            "确认相机有连续画面，照明正常，镜头没有被遮挡。",
            "第二步，核对检测程序是否收到了对应的图像。",
            "如果有照片，却查不到检测结果，就要回看该时段的运行日志。",
            "第三步，逐条检查任务编号、拍摄时间和归档路径。",
            "若照片保存在别的任务下，先核对来源，再修正关联。"],
            ["核查两侧相机和照明", "核对图像输入与检测日志", "核对任务编号、时间和照片归属"])
        add("advice", "补巡时需要留下哪些证据", "复查准备", "按原路线保留可对照的记录", [
            "如果核查后仍有空白区段，建议把这些位置列入补巡清单。",
            "经过对应位置时，先拍摄包含里程和周边参照物的全景。",
            "发现裂缝，补拍两端和宽度测点，标注照片覆盖的范围。",
            "发现渗水，记录湿润边界，另行注明是否有滴水或流水。",
            "遇到模糊、遮挡或曝光异常，请在同一机位复拍。",
            "补巡完成后，保留两次任务各自的原始记录，方便追溯。"],
            ["标记空白区段，复拍相同位置", "裂缝记录端点和宽度测点", "渗水记录边界和出水状态", "分别保留原始记录"])


def plan_patrol(brief, *, sample=False):
    n, cases = brief["counts"], brief["cases"]
    scenes = []

    def add(kind, title, kicker, detail, lines, points, photos=None):
        scene = dict(kind=kind, title=title, kicker=kicker, detail=detail, day=brief["day"],
                     lines=lines, points=points, photos=photos or [])
        if sample:
            scene["disclosure"] = "模拟样例  /  仿真照片与示例数据  /  非现场研判结论"
        scenes.append(scene)
        return scene

    # Prefer a reviewed deterioration, then a second defect type when possible.
    focus = cases[:1]
    if len(cases) >= 2:
        focus.append(next((c for c in cases[1:] if c["category"] != cases[0]["category"]
                           and c["history"][-1]["photo"]), cases[1]))
    reviewed, worsened = n["reviewed"], n["worsened"]
    result = (f"已复核{reviewed}处，其中确认恶化{worsened}处。" if reviewed
              else "目前还没有人工复核结论，恶化处数待确认。")
    lines = ["大家好，我是数字巡检员小优。"]
    if sample:
        lines.append("这是一份使用仿真照片和示例数据制作的模拟汇报。")
    lines.append(f"下面汇报{_date(brief['day'])}的地铁隧道巡检情况。")
    if cases:
        lines += [f"本次往返巡检，共记录{n['total']}处病害。",
                  f"其中裂缝{n['crack']}处，渗水{n['water']}处" + (f"，其他病害{n['other']}处。" if n["other"] else "。")]
    else:
        lines += ["本次往返巡检，没有形成可统计的病害档案。",
                  "检测是否有效、拍摄范围是否完整，还需要核实。"]
    lines.append(result)
    if n["comparable"]:
        lines.append(f"能比较读数的有{n['comparable']}处，其中{n['raw_increase']}处的测值高于对照期。")
    if n["pending"]:
        cracks = sum(r["category"] == "crack" for r in brief["pending"])
        water = sum(r["category"] == "water" for r in brief["pending"])
        lines += [f"另有{n['pending']}条观测还在核对，不计入病害总数。",
                  f"待核记录中，裂缝有{cracks}条，渗水有{water}条。"]
    add("overview", "本次巡检情况速览", "巡检快报", "往返一次  /  同一病害只计一次", lines,
        ["本趟没有已关联的病害档案", "核实覆盖情况后再作判断"],
        [_photo(c["history"][-1], c["title"]) for c in focus])
    scenes[0]["stats"] = [
        {"label": label, "value": str(value) if value is not None else "待核", "note": note}
        for label, value, note in [("裂缝", n["crack"], "处  /  已建档"), ("渗水", n["water"], "处  /  已建档"),
                                   ("确认恶化", worsened, f"已复核 {reviewed} 处"),
                                   ("测值增加", n["raw_increase"], f"可比 {n['comparable']} 处")]]
    if n["total"] or n["pending"]:
        photos = [_photo(c["history"][-1], c["title"]) for c in cases[:10]]
        photos += [_photo(r, "待核 · " + r["location"]) for r in brief["pending"][:2]]
        lines = ["同一位置在往返途中可能被多次拍到，我们按档案合并统计。"]
        if len(focus) == 2:
            lines.insert(0, f"巡检车共停车{brief['stops']}次，确认并记录了{brief['confirmed']}次病害观测。")
        if n["new"]:
            lines.append(f"这次新建了{n['new']}份档案，建档日期并不代表病害出现的时间。")
        if n["missing_photos"]:
            lines.append(f"有{n['missing_photos']}条记录缺少可用的照片，画面中会保留提示。")
        if n["not_seen"]:
            lines.append(f"历史档案中有{n['not_seen']}处本趟未能对应，仍要回看原位置。")
        if len(cases) > 2:
            for case in [item for item in cases if item not in focus][:2]:
                lines.append(f"{case['location']}的{case['label']}，{case['history'][-1]['value']}。")
        if n["unassessable"]:
            lines.append(f"有{n['unassessable']}处不具备读数对比条件，后续要补齐依据。")
        add("gallery", "本趟观测与照片", "巡检档案", "按档案选取本次观测  /  待核记录单独标记", lines,
            [f"本趟新建档案 {n['new']} 处  ·  待核观测 {n['pending']} 条  ·  缺图 {n['missing_photos']} 条"], photos)
    for index, case in enumerate(focus, 1):
        _case_scenes(add, case, index)
    if len(focus) < 2:
        _checks(add, brief)

    lines = ["综合这次巡检结果，我们把后续工作分成以下几项。"]
    points, cues = [], []
    if reviewed:
        cues.append(0)
        lines.append(f"已经复核了{reviewed}处病害，其中{worsened}处确认恶化。")
        if worsened:
            lines.append("请优先把确认恶化的点位和前后两次照片交给专业人员复查。")
        points.append(f"人工确认恶化 {worsened} 处  /  已复核 {reviewed} 处")
    if n["comparable"]:
        cues.append(len(lines) if points else 0)
        lines += [f"读数上升的有{n['raw_increase']}处，判断时要同时考虑取景和测量误差。",
                  "同一个位置，镜头距离或角度发生变化，也会影响结果。",
                  "复查前，请先核对设备标定、测量单位和两次的覆盖范围。"]
        points.append(f"测值增加 {n['raw_increase']} 处  /  结合标定、误差与覆盖范围复查")
    if n["total"] > reviewed:
        cues.append(len(lines) if points else 0)
        lines.append(f"仍有{n['total']-reviewed}处病害没有复核结论，暂时保留原始记录。")
        points.append(f"未复核 {n['total']-reviewed} 处  /  保留原图和原始测值")
    if n["pending"] or not cases:
        cues.append(len(lines) if points else 0)
        lines += ["待核的照片应先确认归属，避免把相邻病害合并到一起。" if n["pending"]
                  else "这次没有已归档的病害，仍要核实检测和覆盖情况。",
                  "当证据不完整时，我们无法据此排除未被发现的问题。"]
        points.append("逐项核实检测有效性和照片归属")
    lines.append("本次汇报供巡检复查使用，现场处置仍需专业人员确认。")
    add("verdict", "综合研判与复核顺序", "研判结果", "人工意见与测量变化分别统计", lines, points)
    scenes[-1]["screen_lines"] = cues

    lines, points, cues = [], [], []
    if n["crack"]:
        cues.append(len(lines))
        lines += ["对于裂缝，建议优先复测相同位置的长度和宽度。",
                  "把端点、测量方向和标尺放进画面，保留能重复定位的参照物。",
                  "如果复测证实裂缝在发展，请安排专项检查，评估维修需求。"]
        points.append("裂缝  /  标记端点，复测同一位置的长度与宽度")
    if n["water"]:
        cues.append(len(lines))
        lines += ["对于渗水，建议复拍湿润区域的全貌，另拍出水点的近景。",
                  "把边界、出水状态和拍摄时间一起记录，便于下一次对照。",
                  "建议由养护人员核查附近接缝和排水状况，再确定处理方案。"]
        points.append("渗水  /  复拍边界和出水点，补记出水状态")
    if not points:
        cues.append(0)
        lines += ["建议先整理这次任务的里程、拍摄方向和各相机的采集时间。",
                  "把没有有效画面的区段单独列出，交给复查人员逐段确认。"]
        points.append("先核实任务覆盖和观测归属，再安排复查")
    actions = brief["actions"]
    if any("标定版本" in a for a in actions):
        lines.append("根据本次研判记录，还需要补录设备的标定版本。")
    cues.append(len(lines))
    if len(focus) < 2:
        lines += ["复查清单应标明具体位置、责任人和计划复查时间。",
                  "复拍后，请将原图和新图并排核对，记录无法比较的原因。",
                  "如果两次记录互相矛盾，保留两份原件，交由复核人员确认。"]
    cues.append(len(lines)+1)
    lines += ["最后，请把复核意见和处理结果写回对应档案。",
              "下一次巡检时，按清单回到原位置，逐项检查处理效果。",
              "以上就是本次巡检汇报，感谢收看。"]
    points += ["记录复核意见、责任人和处理结果", "下次巡检回到原位置，逐项核对处理效果"]
    add("advice", "处理建议与下次巡检", "行动建议", "复测  /  记录  /  跟踪", lines, points)
    scenes[-1]["screen_lines"] = cues
    return scenes
