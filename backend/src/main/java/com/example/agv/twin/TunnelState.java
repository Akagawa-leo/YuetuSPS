package com.example.agv.twin;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.example.agv.entity.AgvFlaw;
import com.example.agv.entity.AgvSensorRecord;
import com.example.agv.entity.AgvTask;
import com.example.agv.mapper.AgvFlawMapper;
import com.example.agv.mapper.AgvSensorRecordMapper;
import com.example.agv.mapper.AgvTaskMapper;
import com.example.agv.service.AgvMovementStateService;
import org.springframework.stereotype.Service;
import java.util.*;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

@Service
public class TunnelState {
    private static final Pattern METRES = Pattern.compile("\\d+(?:\\.\\d+)?");
    public static final Map<String, String> TYPES = Map.of(
            "cable", "线缆脱落", "crack", "墙壁裂痕", "water", "渗水", "light", "照明失效");
    private final AgvTaskMapper tasks;
    private final AgvFlawMapper flaws;
    private final AgvSensorRecordMapper sensors;
    private final AgvMovementStateService movement;
    private volatile long unitySeen;
    private volatile long unityTask;

    public TunnelState(AgvTaskMapper tasks, AgvFlawMapper flaws, AgvSensorRecordMapper sensors,
                       AgvMovementStateService movement) {
        this.tasks = tasks;
        this.flaws = flaws;
        this.sensors = sensors;
        this.movement = movement;
    }

    public static double length(String trip) {
        Matcher match = METRES.matcher(Objects.toString(trip, ""));
        if (!match.find()) return 100;
        double value = Double.parseDouble(match.group());
        return value > 0 && Double.isFinite(value) ? value : 100;
    }

    public AgvTask active() {
        return tasks.selectOne(new QueryWrapper<AgvTask>().eq("task_status", "巡视中")
                .orderByDesc("exec_time", "id").last("LIMIT 1"));
    }

    public void touchUnity(long taskId) {
        this.unityTask = taskId;
        this.unitySeen = System.currentTimeMillis();
    }

    public record Fault(long id, String type, String name, double distance, boolean confirmed, boolean simulated) {}
    public record Reading(String type, String name, String value, String status) {}
    public record Snapshot(int version, long timestamp, String unityMode, boolean active, long taskId,
                           String taskCode, String taskName, double length, String connectionMode,
                           boolean running, String direction, double position, Double speed,
                           String obstacle, Collection<Reading> environment, List<Fault> faults) {}

    // Whitelist fields: never forward credentials, upstream responses, camera URLs or image payloads.
    public Snapshot read() {
        long now = System.currentTimeMillis();
        AgvTask task = active();
        String unity = task != null && now - unitySeen < 5000 && unityTask == task.getId() ? "polling" : "offline";
        if (task == null) return new Snapshot(1, now, unity, false, 0, "", "", 0, "idle",
                false, "stop", 0, 0.0, "unknown", List.of(), List.of());
        long id = task.getId();
        Map<String, Object> status = movement.heartbeat();
        List<Fault> markers = new ArrayList<>();
        for (AgvFlaw flaw : flaws.selectList(new QueryWrapper<AgvFlaw>()
                .select("id", "flaw_name", "flaw_type", "flaw_distance", "confirmed", "source")
                .eq("task_id", id).isNotNull("flaw_distance").orderByAsc("id"))) {
            String name = Objects.toString(flaw.getFlawName(), "");
            String type = TYPES.containsKey(flaw.getFlawType()) ? flaw.getFlawType()
                    : name.contains("裂") ? "crack" : name.contains("水") ? "water" : "marker";
            markers.add(new Fault(flaw.getId(), type, name, flaw.getFlawDistance(),
                    Integer.valueOf(1).equals(flaw.getConfirmed()), "仿真".equals(flaw.getSource())));
        }
        Map<String, Reading> readings = new LinkedHashMap<>();
        for (AgvSensorRecord s : sensors.selectList(new QueryWrapper<AgvSensorRecord>()
                .select("sensor_type", "sensor_name", "sensor_value", "status")
                .eq("task_id", id).orderByDesc("id").last("LIMIT 128"))) {
            readings.putIfAbsent(s.getSensorType(), new Reading(s.getSensorType(), s.getSensorName(),
                    s.getSensorValue(), s.getStatus()));
        }
        Reading person = readings.get("person");
        String obstacle = person == null ? "unknown" : "正常".equals(person.status()) ? "clear" : "person";
        return new Snapshot(1, now, unity, true, id, task.getTaskCode(), task.getTaskName(), length(task.getTaskTrip()),
                Objects.toString(status.get("connectionMode"), "unknown"), Boolean.TRUE.equals(status.get("isRunning")),
                Objects.toString(status.get("direction"), "stop"), number(status.get("currentPosition"), 0.0),
                number(status.get("speed"), null), Objects.toString(status.get("obstacle"), obstacle), readings.values(), markers);
    }

    private static Double number(Object value, Double fallback) {
        try {
            double result = Double.parseDouble(String.valueOf(value));
            return Double.isFinite(result) ? result : fallback;
        } catch (NumberFormatException e) { return fallback; }
    }
}
