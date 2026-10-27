import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "10s", target: 20 },  // ramp-up
    { duration: "20s", target: 50 },  // steady load
    { duration: "10s", target: 0 },   // ramp-down
  ],
  thresholds: {
    http_req_duration: ["p(95)<500"], // p95 within 500 ms target
    http_req_failed: ["rate<0.01"],   // error rate < 1%
  },
};

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";

const SAMPLE_PAYLOAD = JSON.stringify({
  match: {
    innings: 1,
    over: 20,
    ball_in_over: 3,
    score: 110,
    wickets: 2,
  },
  batsman: "Virat Kohli",
  bowler_type: "pace_right_arm",
  options: {
    top_k: 3,
  },
});

export default function () {
  const params = {
    headers: { "Content-Type": "application/json" },
  };

  // 1. Health check
  const healthRes = http.get(`${BASE_URL}/healthz`);
  check(healthRes, { "health is 200": (r) => r.status === 200 });

  // 2. Recommendation endpoint
  const recRes = http.post(`${BASE_URL}/v1/recommendation`, SAMPLE_PAYLOAD, params);
  check(recRes, {
    "recommendation succeeded (200)": (r) => r.status === 200,
    "has recommendations": (r) => {
      try {
        const body = JSON.parse(r.body);
        return body.recommendations && body.recommendations.length > 0;
      } catch (e) {
        return false;
      }
    },
  });

  sleep(0.05);
}
