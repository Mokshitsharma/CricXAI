"""Locust load test for CricXAI recommendation endpoint.

Usage:
    locust -f scripts/locustfile.py --host http://localhost:8000 --users 50 --spawn-rate 5 --run-time 1m --headless
"""

from locust import HttpUser, task, between
import json

SAMPLE_PAYLOAD = {
    "match": {
        "innings": 1,
        "over": 20,
        "ball_in_over": 3,
        "score": 110,
        "wickets": 2,
    },
    "batsman": "Virat Kohli",
    "bowler_type": "pace_right_arm",
    "options": {
        "top_k": 3,
    },
}


class CricXAIUser(HttpUser):
    wait_time = between(0.05, 0.2)

    @task(3)
    def test_recommendation(self):
        with self.client.post(
            "/v1/recommendation",
            json=SAMPLE_PAYLOAD,
            headers={"Content-Type": "application/json"},
            catch_response=True,
        ) as response:
            if response.status_code == 200:
                data = response.json()
                if "recommendations" in data and len(data["recommendations"]) > 0:
                    response.success()
                else:
                    response.failure("Missing recommendations in response")
            else:
                response.failure(f"HTTP {response.status_code}")

    @task(1)
    def test_healthz(self):
        self.client.get("/healthz")
