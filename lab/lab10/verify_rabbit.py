import base64
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KUBECTL = os.getenv("KUBECTL", str(ROOT.parent / "k8s-tools/bin/kubectl"))
NAMESPACE = "boardy"
report = []


def run(*args, input_text=None):
    result = subprocess.run(args, input=input_text, text=True, capture_output=True)
    if result.returncode:
        raise RuntimeError(f"{' '.join(args)}\n{result.stdout}\n{result.stderr}")
    return result.stdout.strip()


def kube(*args, input_text=None):
    return run(KUBECTL, "--context", "k3d-boardy-lab9", "-n", NAMESPACE, *args, input_text=input_text)


def pods():
    data = json.loads(kube("get", "pods", "-l", "app=api", "-o", "json"))
    return [item["metadata"]["name"] for item in data["items"] if "deletionTimestamp" not in item["metadata"]]


def queue_name(pod):
    return f"boardy.api.events.{pod}"


def dlq_name(pod):
    return f"boardy.api.dlq.{pod}"


def publish(event_id, event_type="new_ad_channel", data=None):
    event = {"type": event_type, "data": {"event_id": event_id, **(data or {"id": 0, "title": event_id, "price": "1.00"})}}
    encoded = base64.b64encode(json.dumps(event).encode()).decode()
    code = (
        'require "vendor/autoload.php"; '
        '$app = require "bootstrap/app.php"; '
        '$app->make(Illuminate\\Contracts\\Console\\Kernel::class)->bootstrap(); '
        f'$event = json_decode(base64_decode("{encoded}"), true); '
        'echo App\\Support\\RabbitMQ::publish($event["type"], $event["data"]);'
    )
    kube("exec", "deploy/php", "--", "php", "-r", code)


def queues():
    command = 'rabbitmqadmin -u "$RABBITMQ_DEFAULT_USER" -p "$RABBITMQ_DEFAULT_PASS" queues list --columns name,message_count,consumer_count --table-style psql'
    output = kube("exec", "deploy/rabbitmq", "--", "sh", "-c", command)
    result = {}
    for line in output.splitlines():
        fields = [field.strip() for field in line.strip().strip("|").split("|")]
        if len(fields) == 3 and fields[0].startswith("boardy.api."):
            result[fields[0]] = {"messages": int(fields[1]), "consumers": int(fields[2])}
    return result


def processed(event_id, pod):
    source = f"""
import json
from app.database import get_connection
db = get_connection()
with db.cursor() as cur:
    cur.execute("SELECT consumer_id FROM processed_event_consumers WHERE event_id=%s", ("{event_id}",))
    print(json.dumps([row['consumer_id'] for row in cur.fetchall()]))
db.close()
"""
    return json.loads(kube("exec", "-i", pod, "--", "python", "-", input_text=source))


def wait_for(check, timeout=30):
    deadline = time.monotonic() + timeout
    last = None
    while time.monotonic() < deadline:
        try:
            last = check()
            if last:
                return last
        except Exception as exc:
            last = str(exc)
        time.sleep(0.5)
    raise AssertionError(f"timeout: {last}")


def check(name, condition, detail):
    report.append({"name": name, "ok": bool(condition), "detail": detail})
    print(f"{'OK' if condition else 'FAIL'} {name}: {detail}")


def stop_apis():
    kube("scale", "deployment/api", "--replicas=0")
    kube("wait", "--for=delete", "pod", "-l", "app=api", "--timeout=90s")


def start_apis():
    kube("scale", "deployment/api", "--replicas=2")
    kube("rollout", "status", "deployment/api", "--timeout=180s")
    current = pods()
    wait_for(lambda: (lambda state: state if len(current) == 2 and all(state.get(queue_name(pod), {}).get("consumers") == 1 for pod in current) else None)(queues()), timeout=60)
    return current


def wait_processed(event_id, expected_pods):
    return wait_for(lambda: (lambda rows: rows if all(pod in rows for pod in expected_pods) else None)(processed(event_id, expected_pods[0])))


def main():
    current = wait_for(lambda: (lambda current: current if len(current) == 2 else None)(pods()), timeout=60)

    duplicate_id = f"dup-{uuid.uuid4()}"
    publish(duplicate_id)
    publish(duplicate_id)
    duplicate_rows = wait_processed(duplicate_id, current)
    time.sleep(2)
    duplicate_logs = [kube("logs", pod, "--tail=300") for pod in current]
    check("duplicate", len(duplicate_rows) == 2 and all("rabbit.duplicate_skipped" in log and duplicate_id in log for log in duplicate_logs), duplicate_rows)

    offline_id = f"offline-{uuid.uuid4()}"
    stop_apis()
    publish(offline_id)
    queued = wait_for(lambda: (lambda state: state if all(state.get(queue_name(pod), {}).get("messages") == 1 for pod in current) else None)(queues()))
    check("consumer-down-queue", True, {queue_name(pod): queued[queue_name(pod)] for pod in current})
    current = start_apis()

    broker_id = f"broker-{uuid.uuid4()}"
    stop_apis()
    publish(broker_id)
    kube("delete", "pod", "-l", "app=rabbitmq", "--wait=false")
    kube("rollout", "status", "deployment/rabbitmq", "--timeout=180s")
    persisted = wait_for(lambda: (lambda state: state if all(state.get(queue_name(pod), {}).get("messages") == 1 for pod in current) else None)(queues()), timeout=60)
    check("broker-restart-persistent", True, {queue_name(pod): persisted[queue_name(pod)] for pod in current})
    current = start_apis()

    poison_id = f"poison-{uuid.uuid4()}"
    before_dead = queues()
    baseline = {pod: before_dead.get(dlq_name(pod), {}).get("messages", 0) for pod in current}
    publish(poison_id, "user.renamed", {"id": "not-an-integer", "new_name": "Broken"})
    dead = wait_for(lambda: (lambda state: state if all(state.get(dlq_name(pod), {}).get("messages") == baseline[pod] + 1 for pod in current) else None)(queues()), timeout=45)
    check("dlq-after-retries", True, {dlq_name(pod): dead[dlq_name(pod)] for pod in current})

    failed = [item for item in report if not item["ok"]]
    output = ROOT / "lab/lab10/evidence/rabbit-failover-current.json"
    output.write_text(json.dumps({"checks": report, "passed": not failed}, ensure_ascii=False, indent=2) + "\n")
    print(f"REPORT {output}: {len(report) - len(failed)}/{len(report)}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
