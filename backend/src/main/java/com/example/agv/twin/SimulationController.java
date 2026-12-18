package com.example.agv.twin;

import com.example.agv.common.AjaxResult;
import com.example.agv.entity.AgvFlaw;
import com.example.agv.entity.AgvTask;
import com.example.agv.mapper.AgvFlawMapper;
import org.springframework.web.bind.annotation.*;
import java.time.LocalDateTime;
import java.util.Map;
import java.util.Objects;

@RestController
@RequestMapping("/agv/simulation")
public class SimulationController {
    private final TunnelState tunnel;
    private final AgvFlawMapper flaws;

    public SimulationController(TunnelState tunnel, AgvFlawMapper flaws) {
        this.tunnel = tunnel;
        this.flaws = flaws;
    }

    @GetMapping("/role")
    public Map<String, String> role(@RequestAttribute("yuetuRole") String role) {
        return Map.of("role", role);
    }

    @GetMapping("/state")
    public TunnelState.Snapshot state() {
        return tunnel.read();
    }

    public record Preset(Long taskId, String type, Double distance) {}

    @PostMapping("/faults")
    public AjaxResult trigger(@RequestBody Preset preset) {
        AgvTask task = tunnel.active();
        if (task == null || !task.getId().equals(preset.taskId())) return AjaxResult.error("请先启动对应任务");
        if (preset.type() == null || !TunnelState.TYPES.containsKey(preset.type())) return AjaxResult.error("未知故障类型");
        Double distance = preset.distance();
        if (distance == null || !Double.isFinite(distance) || distance < 0 || distance > TunnelState.length(task.getTaskTrip())) {
            return AjaxResult.error("故障位置应在本次巡检里程内");
        }
        AgvFlaw flaw = new AgvFlaw();
        flaw.setTaskId(task.getId());
        flaw.setRound(task.getRound());
        flaw.setFlawType(preset.type());
        flaw.setFlawName(TunnelState.TYPES.get(preset.type()));
        flaw.setFlawDistance(distance);
        flaw.setSource("仿真");
        flaw.setShown(0);
        flaw.setConfirmed(0);
        flaw.setUploaded(0);
        flaw.setDeleteFlag(0);
        flaw.setCreateTime(LocalDateTime.now());
        flaws.insert(flaw);
        return AjaxResult.success(flaw.getId());
    }

    @DeleteMapping("/faults/{id}")
    public AjaxResult clear(@PathVariable long id) {
        AgvTask task = tunnel.active();
        AgvFlaw flaw = flaws.selectById(id);
        if (task == null || flaw == null || !Objects.equals(flaw.getTaskId(), task.getId()) || !"仿真".equals(flaw.getSource())) {
            return AjaxResult.error("仅可复位当前任务的模拟故障");
        }
        flaws.deleteById(id);
        return AjaxResult.success(id);
    }
}
