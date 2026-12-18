package com.example.agv.twin;

import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import javax.servlet.FilterChain;
import javax.servlet.ServletException;
import javax.servlet.http.HttpServletRequest;
import javax.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardOpenOption;
import java.security.SecureRandom;
import java.util.Base64;
import java.util.HashMap;
import java.util.Map;

/** Local lab credentials. Only the operator may access legacy APIs, including configuration. */
@Component
public class AccessFilter extends OncePerRequestFilter {
    private final Map<String, String> roles = new HashMap<>();

    public AccessFilter() throws IOException {
        for (String role : new String[]{"admin", "viewer"}) {
            String token = System.getenv("YUETU_" + role.toUpperCase(java.util.Locale.ROOT) + "_TOKEN");
            if (token == null || token.isBlank()) {
                Path key = Path.of("data", role + ".key");
                Files.createDirectories(key.getParent());
                if (Files.notExists(key)) {
                    byte[] bytes = new byte[32];
                    new SecureRandom().nextBytes(bytes);
                    Files.writeString(key, Base64.getUrlEncoder().withoutPadding().encodeToString(bytes), StandardOpenOption.CREATE_NEW);
                }
                token = Files.readString(key).trim();
            }
            if (token.length() < 24 || roles.put("Bearer " + token, role) != null) {
                throw new IllegalArgumentException("Use distinct Yuetu tokens of at least 24 characters");
            }
        }
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws IOException, ServletException {
        String role = roles.get(request.getHeader("Authorization"));
        String path = request.getRequestURI();
        boolean readOnly = "GET".equals(request.getMethod()) &&
                ("/agv/simulation/state".equals(path) || "/agv/simulation/role".equals(path));
        response.setHeader("Cache-Control", "no-store");
        if ("GET".equals(request.getMethod()) && "/tea".equals(path)) {
            // UnityController verifies a short-lived ticket bound to a single active task.
            chain.doFilter(request, response);
            return;
        }
        if (role == null || (!readOnly && !"admin".equals(role))) {
            response.sendError(role == null ? 401 : 403);
            return;
        }
        request.setAttribute("yuetuRole", role);
        chain.doFilter(request, response);
    }
}
