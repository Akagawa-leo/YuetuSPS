package com.example.agv.twin;

import com.example.agv.common.AjaxResult;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import javax.servlet.http.HttpServletRequest;
import java.time.Duration;
import java.util.*;
import java.util.stream.Collectors;

/** Matches the existing Unity Config, FileController and HttpPinger without changing the scene. */
@RestController
public class UnityController {
    private final TunnelState tunnel;
    private volatile Ticket current;
    private record Ticket(long task, String key, long expires) {}
    public record Decal(String name, String type, double xpos, double ypos, double rate, String imageUrl) {}
    public record Config(String name, String url, double interval, double luminance, int length,
                         double cameraHeight, double cameraAngle, double cameraFocal,
                         Map<String,List<Decal>> flawList, Map<String,List<String>> soundList) {}

    public UnityController(TunnelState tunnel) { this.tunnel = tunnel; }

    @PostMapping("/agv/simulation/unity/{id}")
    public AjaxResult export(@PathVariable long id, HttpServletRequest request) {
        var state = tunnel.read();
        if (!state.active() || state.taskId() != id) return AjaxResult.error("任务未在巡视中");
        List<Decal> decals = new ArrayList<>();
        for (var fault : state.faults()) {
            if (fault.distance() < 0 || fault.distance() > state.length()) continue;
            if (fault.type().equals("crack")) {
                decals.add(new Decal(fault.name(), "裂缝", fault.distance(), 4, 1, "Crack/裂缝01.png"));
            } else if (fault.type().equals("water")) {
                decals.add(new Decal(fault.name(), "渗水", fault.distance(), 4, 1, "Water/水渍1.png"));
            }
        }
        // The prefab is centred at z = 16*i, spanning eight metres each side.
        int segments = (int)Math.ceil((state.length() + 8) / 16);
        if (segments > 128) return AjaxResult.error("本次任务过长，请按区段导出（每段最多 2040 米）");
        Ticket link = current;
        if (link == null || link.task() != id || link.expires() < System.currentTimeMillis() + 60000) {
            link = new Ticket(id, UUID.randomUUID().toString(), System.currentTimeMillis() + Duration.ofHours(8).toMillis());
            current = link;
        }
        String url = "http://127.0.0.1:" + request.getLocalPort() + "/tea?ticket=" + link.key();
        return AjaxResult.success(new Config("Yuetu-" + id, url, 0.5, 1, segments, 4.2, 0, 35,
                Map.of("flaws", decals), Map.of("sounds", List.of())));
    }

    // The built-in pinger can only GET a URL and render plain text. Do not put an admin key in that URL.
    @GetMapping(value="/tea", produces="text/plain;charset=UTF-8")
    public String tea(@RequestParam String ticket) {
        Ticket link = current;
        if (link == null || !link.key().equals(ticket) || link.expires() <= System.currentTimeMillis()) {
            throw new ResponseStatusException(HttpStatus.FORBIDDEN);
        }
        var state = tunnel.read();
        if (!state.active() || state.taskId() != link.task()) throw new ResponseStatusException(HttpStatus.GONE);
        tunnel.touchUnity(state.taskId());
        String direction = !state.running() ? "停止" : "backward".equals(state.direction()) ? "后退" : "前进";
        String obstacle = switch (state.obstacle()) {
            case "unknown" -> "未知";
            case "person" -> "人员靠近";
            case "clear" -> "未检出";
            default -> state.obstacle();
        };
        String environment = state.environment().stream().limit(4)
                .map(r -> r.name() + " " + r.value()).collect(Collectors.joining("  "));
        String faults = state.faults().stream().sorted(Comparator.comparingLong(TunnelState.Fault::id).reversed())
                .limit(4).map(f -> f.name() + " " + f.distance() + "m").collect(Collectors.joining("  "));
        String text = state.taskCode() + "  " + direction + "  " + state.position() + "/" + state.length() + "m  "
                + Objects.toString(state.speed(), "--") + "m/s\n障碍物 " + obstacle + "  " + environment
                + "\n故障 " + state.faults().size() + "  " + faults;
        return text.replace('<', '＜').replace('>', '＞');
    }
}
