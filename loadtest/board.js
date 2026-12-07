import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "5s", target: 20 },
    { duration: "20s", target: 50 },
    { duration: "5s", target: 0 },
  ],
  thresholds: {
    http_req_failed: ["rate<0.01"],
    http_req_duration: ["p(95)<250"],
  },
};

const BASE_URL = __ENV.API_URL || "http://api:8000";
const USER_EMAIL = __ENV.LOADTEST_EMAIL || "seeduser0@teamflow.app";
const USER_PASSWORD = __ENV.LOADTEST_PASSWORD || "seed-password-123";

export function setup() {
  const loginRes = http.post(
    `${BASE_URL}/auth/login`,
    JSON.stringify({ email: USER_EMAIL, password: USER_PASSWORD }),
    { headers: { "Content-Type": "application/json" } },
  );
  if (loginRes.status !== 200) {
    throw new Error(`Login failed (${loginRes.status}): ${loginRes.body}`);
  }
  const token = loginRes.json("access_token");
  const projectsRes = http.get(`${BASE_URL}/projects`, {
    headers: { Authorization: `Bearer ${token}` },
  });
  if (projectsRes.status !== 200) {
    throw new Error(`Projects list failed (${projectsRes.status})`);
  }
  const projects = projectsRes.json();
  const flagship = projects.find((p) => p.name === "Flagship Scale Project") || projects[0];
  if (!flagship) {
    throw new Error("No projects found for loadtest user");
  }
  return { token, projectId: flagship.id };
}

export default function (data) {
  const headers = {
    Authorization: `Bearer ${data.token}`,
    "Content-Type": "application/json",
  };

  const roll = Math.random();
  let res;
  if (roll < 0.6) {
    res = http.get(`${BASE_URL}/projects/${data.projectId}/tasks?sort=position&limit=50`, {
      headers,
      tags: { endpoint: "board_list" },
    });
    check(res, { "board list 200": (r) => r.status === 200 });
  } else if (roll < 0.8) {
    res = http.get(`${BASE_URL}/projects/${data.projectId}/tasks?q=migration&limit=20`, {
      headers,
      tags: { endpoint: "board_search" },
    });
    check(res, { "board search 200": (r) => r.status === 200 });
  } else if (roll < 0.9) {
    res = http.get(`${BASE_URL}/projects/${data.projectId}/tasks?priority=urgent&limit=50`, {
      headers,
      tags: { endpoint: "board_priority" },
    });
    check(res, { "board priority 200": (r) => r.status === 200 });
  } else {
    const idemKey = `k6-${__VU}-${__ITER}-${Date.now()}`;
    res = http.post(
      `${BASE_URL}/projects/${data.projectId}/tasks`,
      JSON.stringify({
        title: `Loadtest item VU${__VU}-${__ITER}`,
        status: "todo",
        priority: "medium",
      }),
      {
        headers: { ...headers, "Idempotency-Key": idemKey },
        tags: { endpoint: "task_create" },
      },
    );
    check(res, { "task create 201": (r) => r.status === 201 });
  }

  sleep(0.05);
}
