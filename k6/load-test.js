import http from "k6/http";
import { check, sleep } from "k6";

export const options = {
  stages: [
    { duration: "10s", target: 25 },
    { duration: "20s", target: 100 },
    { duration: "10s", target: 0 },
  ],
  thresholds: {
    http_req_duration: ["p(95)<150"], // 95% of predictions served under 150ms
    http_req_failed: ["rate<0.01"],
  },
};

const BASE_URL = __ENV.BASE_URL || "http://localhost:8000";

const SAMPLE_PAYLOAD = JSON.stringify({
  match_id: 1384428,
  ball_number: 142,
  innings: 2,
  batting_team: "India",
  bowling_team: "Australia",
  striker: "V Kohli",
  bowler: "MA Starc",
  runs_off_bat: 4,
  extras: 0,
  current_score: 165,
  wickets_fallen: 3,
  target_runs: 275,
  required_run_rate: 6.87,
  balls_remaining: 96,
  match_phase: "middle"
});

export default function () {
  const params = {
    headers: { "Content-Type": "application/json" },
  };

  // 1. Health check
  const healthRes = http.get(`${BASE_URL}/v1/health`);
  check(healthRes, { "health is 200": (r) => r.status === 200 });

  // 2. Predict endpoint (evaluates LRU cache hit ratio)
  const predictRes = http.post(`${BASE_URL}/v1/predict`, SAMPLE_PAYLOAD, params);
  check(predictRes, {
    "predict succeeded": (r) => r.status === 200,
  });

  sleep(0.05);
}
