INSERT INTO agv_task (task_code, task_name, start_pos, task_trip, creator, executor, task_status, uploaded)
VALUES ('SPS-001', '隧道东线巡检', '东入口', '160米', '巡检组', '演示员', '待巡视', 0),
       ('SPS-002', '隧道西线复查', '西入口', '320米', '巡检组', '演示员', '待巡视', 0);

INSERT INTO agv_flaw (task_id, round, flaw_type, flaw_name, flaw_desc, flaw_distance, confirmed, uploaded, level, source)
VALUES (1, 1, '结构缺陷', '壁面裂缝', '演示点位，需人工复核', 8.5, 0, 0, '中', '模拟巡检'),
       (1, 1, '渗漏缺陷', '顶部渗水', '演示点位，已复核', 72.0, 1, 0, '低', '模拟巡检');
