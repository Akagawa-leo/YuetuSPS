"""Turn a task's archived evidence into a Chinese news programme.

Only controlled phrases and recorded numeric values enter the speech engine.
Review notes and unrestricted model text stay in the evidence bundle.
"""
from __future__ import annotations

from datetime import date
import re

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
    return f"{name}读数 {'多' if delta > 0 else '少'}了{amount}{unit}"


def _reading(row, metric):
    """Use the identical unit and precision as the photo, without repeating its heading."""
    if metric in METRICS:
        name, unit = METRICS[metric]
        for part in row["value"].split("，"):
            if part.startswith(name + " ") and part.endswith(unit):
                return part[len(name)+1:].replace(" ", "")
    return None


def _case_scenes(add, case, index):
    history = case["history"]
    start = history[0]
    old, current = _pair(case)
    label, location = case["label"], case["location"]
    kicker = f"重点追踪  /  0{index}"
    lines = [f"{'先来看' if index == 1 else '接下来关注'} {location}处的{label}。"]
    if old and case["comparable"]:
        lines.append(f"和{_date(old['day'])}相比，{_delta(case)}。" if case["raw_delta"]
                     else _delta(case) + "。")
    else:
        lines.append(f"这次巡检，{current['value']}。")
        if old and case["raw_delta"] is not None:
            lines.append("两次测量条件不同，暂时无法判断变化。")
        elif not old and not case["review"]:
            lines.append("目前只有本次记录，暂时无法判断变化。")
    if current["photo"] is None or (old and not old["photo"]):
        lines.append("对照照片不全，请补查原图。")
    if case["review"]:
        verdict = "人工复核确认恶化" if case["status"] == "worsened" else "人工复核判定未恶化"
        lines.append(f"经人工复核，这处{label}{'已经确认恶化' if case['status'] == 'worsened' else '未见恶化'}。")
    elif case["raw_increase"]:
        verdict = "测值增加  /  待复核"
        lines.append("这里还需要现场复核，才能判断是否恶化。")
    else:
        verdict = "等待复测" if not old else case["conclusion"]
    pair = [_photo(old, "对照期"), _photo(current, "本次巡检")] if old else [_photo(current)]
    add("case", case["title"], kicker, "两期照片对照" if old else "首次观测", lines, [verdict], pair)

    if len(history) == 1:
        if label == "裂缝":
            points = ["标记裂缝两端", "在固定测点测宽", "补拍画面外的末端"]
            lines = ["请在全景照片上 标记裂缝两端的位置。",
                     "选定宽度测点，拍一张带标尺的近照。",
                     "如果末端超出画面，补拍时要和原图 留出一段重叠区域。"]
        elif label == "渗水":
            points = ["标出湿润边界", "定位出水点", "记录滴水或流水情况"]
            lines = ["请沿着湿痕 标出这次的渗水范围。",
                     "以附近的接缝为参照，拍清出水点的位置。",
                     "复查时注意观察 墙面是湿润、滴水，还是已经出现流水。"]
        else:
            points = ["保留位置参照物", "补拍带标尺的近照"]
            lines = ["请拍下病害周围的接缝，方便下次定位。",
                     "再补一张带标尺的近照，确认病害类型和范围。"]
        add("advice", case["label_id"] + "的复拍要点", kicker, location, lines, points)
        return

    # Speak the baseline and the latest value once. Each intermediate image
    # stays in the sequence even when its reading or photo is missing.
    metric = case["metric"]
    first = _reading(start, metric)
    if first:
        subject = {"length": "裂缝的可见长度", "width": "裂缝宽度", "area": "湿润面积"}[metric]
        lines = [f"{_date(start['day'])}首次观测时，{subject}是{first}。"]
    else:
        lines = [f"{_date(start['day'])}首次观测时，{start['value']}。"]
    cues = [0]
    if len(history) <= 5:
        for row in history[1:-1]:
            cues.append(len(lines))
            reading = _reading(row, metric)
            if not row["observation_id"]:
                lines.append(f"{_date(row['day'])}缺少 这个位置的观测记录。")
            elif first and reading:
                day = _date(row["day"])
                lines.append(f"{day}复测，读数是{reading}。" if len(cues) == 2
                             else f"{day}测得{reading}。")
            else:
                lines.append(f"{_date(row['day'])}，{row['value']}。")
        cues.append(len(lines))
    else:
        mid = history[len(history)//2]
        missing = sum(not r["observation_id"] for r in history)
        if missing:
            lines.append(f"期间有{missing}趟巡检 缺少这个点位的记录。")
        if mid["observation_id"]:
            lines.append(f"到{_date(mid['day'])}，{mid['value']}。")
    latest = _reading(current, metric)
    if case["comparable"] and first and latest:
        lines.append(f"这次测得的{METRICS[metric][0]}是{latest}。")
    elif case["comparable"]:
        lines.append(f"到{_date(current['day'])}，{current['value']}。")
    else:
        lines.append(f"最后一张是{_date(history[-1]['day'])}的记录。" if history[-1]["photo"]
                     else "最后一次观测缺少照片，需要补拍。")
    partial = sum(p["coverage"] == "partial" for p in history)
    if partial:
        lines.append(f"其中有{partial}次 只拍到了部分区域，复测时要补全画面。")
    if label == "裂缝":
        point = "对齐两端和周围接缝，核对裂缝范围"
        if current["photo"] and start["photo"]:
            lines.append("回看这组照片时，请留意裂缝两端 与附近接缝的相对位置。")
        if current["width_mm"] is None:
            lines.append("本次没有宽度数据，还不能确定 裂缝是否同时变宽。")
    elif label == "渗水":
        point = "对照湿润边界，检查接缝附近的出水情况"
        if current["photo"] and start["photo"]:
            lines.append("请对照画面中的接缝，查看湿润边界 有没有向外延伸。")
        lines.append("实际出水量 还需要另行测量。"
                     if current["area_cm2"] is not None else "目前没有面积测量值，下次请沿湿痕边缘补测。")
    else:
        point = "核查病害位置和类别"
        lines.append("请按照片上的固定参照物 核对病害位置。")
    scene = add("timeline", case["label_id"] + "的历次观测", "时间回放",
                f"{start['day']} 至 {history[-1]['day']}  /  {len(history)} 个状态", lines,
                [point], [_photo(r) for r in history])
    if len(cues) == len(history):
        scene["screen_lines"] = cues


def _checks(add, brief):
    """Keep the follow-up specific to absent or incomplete observations."""
    n = brief["counts"]
    if n["total"] and not (n["pending"] or n["missing_photos"] or n["not_seen"]):
        return
    lines = []
    if n["not_seen"]:
        lines.append(f"上次记录的病害中，有{n['not_seen']}处 这次没有对应的观测，请回到原位置核查。")
    if n["missing_photos"]:
        lines.append(f"有{n['missing_photos']}条记录缺少原图，建议调取相机备份。")
    if n["pending"]:
        lines.append("请结合里程和拍摄方向，核对待确认的照片 属于哪一处病害。")
    if not n["total"]:
        lines += ["请从起点、折返点和终点 各调取一组左右侧画面。",
                  "沿去程和返程分别检查，标出光线不足、遮挡 或画面中断的位置。",
                  "若原图完整却没有检测结果，请核查相应时段的检测日志。"]
    add("verdict", "需要核查的记录", "档案核查", f"停车 {brief['stops']} 次  /  确认观测 {brief['confirmed']} 条",
        lines, [f"历史点位未关联 {n['not_seen']} 处", f"原图缺失 {n['missing_photos']} 条",
                f"待核观测 {n['pending']} 条"])
    if not n["total"]:
        add("advice", "补巡拍摄要点", "复查准备", "补齐缺失区段的画面", [
            "对缺少有效画面的区段，建议沿原路线补巡。",
            "先拍摄包含里程和周围接缝的全景，再从同一方向拍摄局部。",
            "发现裂缝时，请拍清两端，标出宽度测点和标尺。",
            "发现渗水时，请记录湿润边界，单独拍摄出水点。",
            "如果遇到反光或遮挡，请在同一位置调整照明后复拍。"],
            ["定位缺失区段", "保留全景与局部照片", "裂缝标记端点和宽度测点", "渗水记录边界和出水状态"])


def _gallery(add, brief, focus):
    """Show other locations without replaying the two featured cases."""
    others = [c for c in brief["cases"] if c not in focus]
    pending = brief["pending"]
    photos, lines = [], []
    for c in others[:4]:
        row = c["history"][-1]
        photos.append(_photo(row, c["title"]))
        place = c["location"] + "处"
        fact = f"{place}的{c['label']}，{row['value']}"
        if c["status"] == "worsened":
            fact += "，复核已确认恶化"
        elif c["comparable"] and c["raw_delta"] == 0 and _reading(row, c["metric"]):
            name = METRICS[c["metric"]][0]
            fact = f"{place}的{c['label']}，{name}和上次一样，仍是{_reading(row, c['metric'])}"
        elif c["status"] == "new":
            fact = f"这次在{place} 首次记录到{c['label']}，{row['value']}"
        lines.append(fact + "。")
    for row in pending[:2]:
        photos.append(_photo(row, "待核 · " + row["location"]))
        lines.append(f"{row['location']}还有一条{row['label']}记录，位置需要核实。")
    if not photos:
        return
    title = "其他点位的巡检照片" if focus else "待核观测"
    add("gallery", title, "巡检现场", brief["day"], lines,
        [f"本次巡检  /  {len(photos)} 条观测记录"], photos)["screen_lines"] = list(range(0, len(lines), 2))


def _priorities(add, brief):
    n, cases = brief["counts"], brief["cases"]
    lines, points = [], []

    def priority(title, line):
        points.append(title)
        lines.append(line)

    groups = [(c["location"], c["label"]) for c in cases if c["status"] == "worsened"]
    if groups:
        loc, label = groups[0]
        priority("优先处置  /  " + loc + " · " + label,
                 f"建议优先安排专业人员 到{loc}处核查{label}，评估是否需要专项维修。")
    increased = [c for c in cases if c["raw_increase"] and not c["review"]]
    if increased:
        c = increased[0]
        priority(f"重点复测  /  {c['location']} · {c['label']}",
                 f"{c['location']}处的{c['label']} 也需要尽快复测，核对两次取景范围和测量误差。")
    if n["new"]:
        if n["new"] == n["total"]:
            priority("首次观测  /  标记复查点位",
                     "请保留今天的拍摄位置和方向，下次在原处复拍。")
        else:
            priority(f"跟踪复查  /  {n['new']} 处首次观测",
                     f"另有{n['new']}处首次观测的点位，请在下一趟巡检时 用相同机位拍摄。")
    if n["pending"]:
        priority("核对待查照片", "请把待查照片和沿线参照物逐一比对，确认后再更新统计。")
    if not points:
        if any(_pair(c)[0] for c in cases):
            priority("核对两期测量条件", "请核对两次使用的标尺、测量方向和拍摄距离，再判断变化。")
        elif cases:
            priority("补齐历史记录", "请按本次拍摄的位置，查找能够对照的历史照片。")
        else:
            priority("核实巡检覆盖范围", "本次资料还不足以排除病害，请先确认沿线相机的覆盖范围。")
    if len(points) < 4 and any("标定版本" in a for a in brief["actions"]):
        priority("补录设备标定版本", "复测前请补录设备的标定版本，避免不同的测量尺度 影响判断。")
    add("verdict", "复查优先顺序", "综合研判", "本次巡检  /  建议安排",
        lines, points)["screen_lines"] = list(range(len(points)))


def plan_patrol(brief, *, sample=False):
    n, cases = brief["counts"], brief["cases"]
    scenes = []

    def add(kind, title, kicker, detail, lines, points, photos=None):
        # A single space indicates a phrase boundary. Keep numbers with units.
        lines = [re.sub(r"(?<=\d) (?=米|毫米|平方厘米)|(?<=[侧顶]) (?=\d)", "", line) for line in lines]
        scene = dict(kind=kind, title=title, kicker=kicker, detail=detail, day=brief["day"],
                     lines=lines, points=points, photos=photos or [])
        if sample:
            scene["disclosure"] = "模拟样例  /  仿真照片与示例数据  /  非现场研判结论"
        scenes.append(scene)
        return scene

    focus = cases[:1]
    if len(cases) >= 2:
        focus.append(next((c for c in cases[1:] if c["category"] != cases[0]["category"]
                           and c["history"][-1]["photo"]), cases[1]))
    reviewed, worsened = n["reviewed"], n["worsened"]
    lines = ["大家好，我是巡检员小优。"]
    if cases:
        lines.append(f"{_date(brief['day'])}的{'模拟' if sample else '隧道'}巡检 共发现{n['total']}处病害，"
                     f"其中裂缝{n['crack']}处，渗水{n['water']}处" +
                     (f"，其他病害{n['other']}处。" if n["other"] else "。"))
        if n["comparable"]:
            lines.append(f"有{n['comparable']}处能与前次对比，其中{n['raw_increase']}处 测值上升。")
        if reviewed == worsened == 1:
            lines.append("目前已确认 一处病害恶化。")
        elif reviewed:
            lines.append(f"已复核的{reviewed}处中，有{worsened}处 确认恶化。" if worsened else
                         f"已复核的{reviewed}处 均未发现恶化。")
        else:
            lines.append("是否有病害恶化，还有待人工复核。")
    else:
        lines.append(f"{_date(brief['day'])}的巡检 还没有可确认的病害记录。")
    if n["pending"]:
        cracks = sum(r["category"] == "crack" for r in brief["pending"])
        water = sum(r["category"] == "water" for r in brief["pending"])
        lines.append(f"另有{n['pending']}条待核观测，其中裂缝有{cracks}条，渗水有{water}条。")
    add("overview", "本次巡检情况速览", "巡检快报", f"隧道往返巡检  /  共 {n['total']} 处已建档病害",
        lines, ["本趟没有已关联的病害档案", "巡检覆盖情况待核查"],
        [_photo(c["history"][-1], c["title"]) for c in focus])
    scenes[0]["stats"] = [
        {"label": label, "value": str(value) if value is not None else "待核", "note": note}
        for label, value, note in [("裂缝", n["crack"], "处"), ("渗水", n["water"], "处"),
                                   ("确认恶化", worsened, f"已复核 {reviewed} 处"),
                                   ("测值增加", n["raw_increase"], f"可比 {n['comparable']} 处")]]
    _gallery(add, brief, focus)
    for index, case in enumerate(focus, 1):
        _case_scenes(add, case, index)
    _checks(add, brief)
    _priorities(add, brief)

    lines, points, cues = [], [], []
    if n["crack"]:
        cues.append(len(lines))
        lines += ["裂缝复查时，请在两端设好参照点，沿原来的方向 复测长度。",
                  "在同一测点量取宽度，拍下标尺和裂缝的位置。",
                  "如果复测证实裂缝在发展，建议安排专项检查。"]
        points.append("裂缝  /  复测长度和宽度，必要时安排专项检查")
    if n["water"]:
        cues.append(len(lines))
        lines += ["渗水点要拍下完整的湿润范围，再近距离记录出水状态。",
                  "请养护人员 排查附近的接缝和排水设施，查清水源后 再确定处理方案。"]
        points.append("渗水  /  核查接缝与排水设施，追查水源")
    if not points:
        cues.append(len(lines))
        lines += ["请把缺少有效画面的区段 单独列入补巡清单。",
                  "补巡后，逐段对照相机记录和检测结果，核实有无遗漏。"]
        points.append("复查采集记录和检测结果")
    cues.append(len(lines))
    lines += ["下次巡检，请回到这些位置，逐项核对处理效果。",
              "本次巡检汇报完毕。"]
    points.append("下一趟巡检  /  回到原位置核查处理效果")
    add("advice", "处理建议与下次巡检", "行动建议", "养护复查", lines, points)["screen_lines"] = cues
    return scenes
