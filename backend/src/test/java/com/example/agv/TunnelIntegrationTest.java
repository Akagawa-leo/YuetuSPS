package com.example.agv;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.web.servlet.MockMvc;
import java.nio.file.Files;
import java.nio.file.Path;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest(properties = {"agv.control-mode=mock", "agv.mock-mode=true"})
@ActiveProfiles("demo")
@AutoConfigureMockMvc
class TunnelIntegrationTest {
    private static final String STATE = "/agv/simulation/state";
    private static final String FAULTS = "/agv/simulation/faults";
    @Autowired MockMvc api;

    private String auth(String role) throws Exception {
        String value = System.getenv("YUETU_" + role.toUpperCase() + "_TOKEN");
        return "Bearer " + (value != null ? value : Files.readString(Path.of("data", role + ".key")).trim());
    }

    @Test void operatorViewerAndUnityShareOneTrip() throws Exception {
        String admin = auth("admin"), viewer = auth("viewer");
        api.perform(get(STATE)).andExpect(status().isUnauthorized());
        api.perform(get("/agv/config").header("Authorization", viewer)).andExpect(status().isForbidden());
        api.perform(post("/agv/movement/forward").header("Authorization", viewer)).andExpect(status().isForbidden());
        api.perform(post(FAULTS).header("Authorization", viewer)).andExpect(status().isForbidden());
        api.perform(get(STATE).header("Authorization", viewer)).andExpect(jsonPath("$.active").value(false));
        api.perform(post("/agv/task/start/1").header("Authorization", admin)).andExpect(jsonPath("$.code").value(200));
        api.perform(post("/agv/task/start/2").header("Authorization", admin)).andExpect(jsonPath("$.code").value(500));
        api.perform(post("/agv/movement/forward").header("Authorization", admin)).andExpect(jsonPath("$.code").value(200));
        for (String kind : new String[]{"crack", "water", "light", "cable"}) {
            api.perform(post(FAULTS).header("Authorization", admin).contentType("application/json")
                    .content("{\"taskId\":1,\"type\":\"" + kind + "\",\"distance\":15.5}"))
                    .andExpect(jsonPath("$.code").value(200));
        }
        api.perform(post(FAULTS).header("Authorization", admin).contentType("application/json")
                .content("{\"taskId\":1,\"type\":\"water\",\"distance\":161}"))
                .andExpect(jsonPath("$.code").value(500));
        String export = "/agv/simulation/unity/1";
        api.perform(post(export).header("Authorization", viewer)).andExpect(status().isForbidden());
        String json = api.perform(post(export).header("Authorization", admin))
                .andExpect(jsonPath("$.data.flawList.flaws.length()").value(4))
                .andExpect(jsonPath("$.data.flawList.flaws[0].imageUrl").value("Crack/裂缝01.png"))
                .andExpect(jsonPath("$.data.soundList.sounds.length()").value(0))
                .andReturn().getResponse().getContentAsString(java.nio.charset.StandardCharsets.UTF_8);
        String ticket = new com.fasterxml.jackson.databind.ObjectMapper().readTree(json).path("data").path("url").asText().split("ticket=")[1];
        api.perform(get("/tea").param("ticket", "bad")).andExpect(status().isForbidden());
        api.perform(get("/tea").param("ticket", ticket)).andExpect(status().isOk())
                .andExpect(content().string(org.hamcrest.Matchers.containsString("照明失效")));
        api.perform(get(STATE).header("Authorization", viewer))
                .andExpect(jsonPath("$.speed").value(0.5)).andExpect(jsonPath("$.faults.length()").value(6));
        api.perform(delete(FAULTS+"/1").header("Authorization", admin)).andExpect(jsonPath("$.code").value(500));
        api.perform(delete(FAULTS+"/3").header("Authorization", admin)).andExpect(jsonPath("$.code").value(200));
        api.perform(get(STATE).header("Authorization", viewer)).andExpect(jsonPath("$.unityMode").value("polling"))
                .andExpect(jsonPath("$.faults.length()").value(5));
        api.perform(post("/agv/task/end/1").header("Authorization", admin)).andExpect(jsonPath("$.code").value(200));
        api.perform(post("/agv/task/start/2").header("Authorization", admin)).andExpect(jsonPath("$.code").value(200));
        api.perform(get("/tea").param("ticket", ticket)).andExpect(status().isGone());
        api.perform(get(STATE).header("Authorization", viewer)).andExpect(jsonPath("$.position").value(0))
                .andExpect(jsonPath("$.running").value(false)).andExpect(jsonPath("$.faults.length()").value(0));
    }
}
