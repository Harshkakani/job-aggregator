"""Create (or update) the single cron-job.org job that triggers the workflow hourly from 8:00 to 19:00 India time. Reads .env; run locally only.
   python -m tools.setup_cron           create or update, then show the job
   python -m tools.setup_cron --status  show the job and its latest executions"""
import json
import sys

import httpx
from dotenv import dotenv_values

API = "https://api.cron-job.org"
TITLE = "job-aggregator trigger"
HOURS = list(range(8, 20))  # 8:00 to 19:00, India time
MINUTE = 0


def main():
    env = dotenv_values(".env")
    http = httpx.Client(headers={"Authorization": f"Bearer {env['CRONJOB_API_KEY']}"}, timeout=30)
    jobs = http.get(f"{API}/jobs").raise_for_status().json()["jobs"]
    mine = [j for j in jobs if j["title"] == TITLE]
    if "--status" not in sys.argv:
        job = {
            "title": TITLE, "enabled": True, "saveResponses": True, "requestMethod": 1,  # 1 = POST
            "url": "https://api.github.com/repos/Harshkakani/job-aggregator/dispatches",
            "schedule": {"timezone": "Asia/Kolkata", "expiresAt": 0, "hours": HOURS, "mdays": [-1], "minutes": [MINUTE], "months": [-1], "wdays": [-1]},
            "notification": {"onFailure": True, "onSuccess": False, "onDisable": True},
            "extendedData": {
                "headers": {"Authorization": f"Bearer {env['GH_DISPATCH_TOKEN']}", "Accept": "application/vnd.github+json",
                            "Content-Type": "application/json", "User-Agent": "cron-job.org"},
                "body": json.dumps({"event_type": "run-aggregator"}, separators=(",", ":")),
            },
        }
        if mine:
            http.patch(f"{API}/jobs/{mine[0]['jobId']}", json={"job": job}).raise_for_status()
            print("updated existing job")
        else:
            created = http.put(f"{API}/jobs", json={"job": job})
            print("create:", created.status_code)
            created.raise_for_status()
        jobs = http.get(f"{API}/jobs").raise_for_status().json()["jobs"]
        mine = [j for j in jobs if j["title"] == TITLE]
    for j in mine:  # headers hold the token, so only safe fields are printed
        print({k: j.get(k) for k in ("jobId", "title", "enabled", "url", "requestMethod", "schedule", "lastStatus", "lastExecution", "nextExecution")})
        for h in http.get(f"{API}/jobs/{j['jobId']}/history").json().get("history", [])[:5]:
            print({k: h.get(k) for k in ("date", "status", "statusText", "httpStatus", "duration")})
    print(len(mine), "job(s) with this title")


if __name__ == "__main__":
    main()
