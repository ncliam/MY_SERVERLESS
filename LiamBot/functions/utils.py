import hmac
import hashlib
import json
import os
from google.cloud import tasks_v2
from functools import lru_cache
import subprocess

CONFIG_FILE_PATH = os.path.join(os.path.dirname(__file__), "config.json")

@lru_cache()
def load_config():
    with open(CONFIG_FILE_PATH, "r") as f:
        return json.load(f)


def get_config(key: str, default=None):
    return os.getenv(key) or load_config().get(key, default)


def get_gcloud_project():
    try:
        result = subprocess.run(
            ["gcloud", "config", "get-value", "project"],
            capture_output=True,
            text=True,
            check=True
        )
        return result.stdout.strip()
    except Exception:
        return get_config("FIREBASE_PROJECT")


FIREBASE_PROJECT = get_gcloud_project()
FIREBASE_LOCATION = get_config("FIREBASE_LOCATION")
FIREBASE_QUEUE = get_config("FIREBASE_QUEUE")
FIREBASE_FUNCTION = get_config("FIREBASE_FUNCTION")


def calculate_hmac_sha256(data: str, secret_key: str) -> str:
    hmac_obj = hmac.new(secret_key.encode(), data.encode(), hashlib.sha256)
    return hmac_obj.hexdigest()


def generate_signature(payload: dict, secret_key: str) -> str:
    """Generate HMAC-SHA256 signature for the payload."""
    payload_str = json.dumps(payload, separators=(",", ":"))  # Ensure consistent formatting
    return calculate_hmac_sha256(payload_str, secret_key)


def verify_signature(payload: dict, received_signature: str, secret_key: str) -> bool:
    """Verify the HMAC-SHA256 signature of the payload."""
    payload_str = json.dumps(payload, separators=(",", ":"))  # Ensure consistent formatting
    expected_signature = hmac.new(secret_key.encode(), payload_str.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected_signature, received_signature)


def create_cloud_task(handler_endpoint, payload, secret):
    """Creates a Google Cloud Task for the given docId."""
    # Set up the client
    # Dynamically get the Firebase project ID

    task_handler_url = f"https://{FIREBASE_LOCATION}-{FIREBASE_PROJECT}.cloudfunctions.net/{FIREBASE_FUNCTION}/laundry{handler_endpoint}"
    client = tasks_v2.CloudTasksClient()

    # Generate a signature for the payload
    signature = generate_signature(payload, secret)
    # Construct the fully qualified queue name
    parent = client.queue_path(FIREBASE_PROJECT, FIREBASE_LOCATION, FIREBASE_QUEUE)

    # Create the task
    task = {
        "http_request": {  # Specify the type of request
            "http_method": tasks_v2.HttpMethod.POST,
            "url": task_handler_url,
            "headers": {
                "Content-Type": "application/json",
                "X-Signature": signature,  # Include the signature in the headers
            },
            "body": json.dumps(payload).encode(),  # Convert payload to JSON and encode it
        }
    }
    # Send the task to the queue
    response = client.create_task(request={"parent": parent, "task": task})
    print(f"Created task {response.name}")


def order_enqueue(doc_id: str, secret_key: str) -> None:
    create_cloud_task(handler_endpoint="/order/submit", payload={"docId": doc_id}, secret=secret_key)


def order_notify(shop_order_info: dict, secret_key: str) -> None:
    create_cloud_task(handler_endpoint="/order/sync", payload={
        "notification": shop_order_info,
    }, secret=secret_key)


