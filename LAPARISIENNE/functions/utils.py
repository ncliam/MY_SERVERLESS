import hmac
import hashlib
import json
import os
from google.cloud import tasks_v2
from functools import lru_cache
import subprocess
from kafka import KafkaProducer
from kafka.errors import KafkaError
import logging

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
FIRBASE_FIRESTORE = get_config("FIRBASE_FIRESTORE")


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


# Kafka Configuration
KAFKA_BOOTSTRAP_SERVERS = get_config("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092")
KAFKA_TOPIC_ORDERS = get_config("KAFKA_TOPIC_ORDERS", "orders")

# Initialize Kafka Producer (lazy initialization)
_kafka_producer = None

def get_kafka_producer():
    """Get or create Kafka producer instance."""
    global _kafka_producer
    if _kafka_producer is None:
        try:
            _kafka_producer = KafkaProducer(
                bootstrap_servers=KAFKA_BOOTSTRAP_SERVERS.split(','),
                value_serializer=lambda v: json.dumps(v).encode('utf-8'),
                key_serializer=lambda k: k.encode('utf-8') if k else None,
                acks='all',  # Wait for all replicas to acknowledge
                retries=3,
                max_in_flight_requests_per_connection=1
            )
            logging.info(f"Kafka producer initialized: {KAFKA_BOOTSTRAP_SERVERS}")
        except Exception as e:
            logging.error(f"Failed to initialize Kafka producer: {e}")
            raise
    return _kafka_producer


def send_order_to_kafka(order_data: dict, topic: str = None) -> bool:
    """
    Send order data to Kafka topic.

    Args:
        order_data: Order JSON data to send
        topic: Kafka topic name (default from config)

    Returns:
        bool: True if successful, False otherwise
    """
    if topic is None:
        topic = KAFKA_TOPIC_ORDERS

    try:
        producer = get_kafka_producer()

        # Use order ID as key for partitioning
        order_key = order_data.get('id') or order_data.get('key')

        # Send message to Kafka
        future = producer.send(
            topic=topic,
            key=order_key,
            value=order_data
        )

        # Wait for confirmation (with timeout)
        record_metadata = future.get(timeout=10)

        # Flush to ensure all messages are sent (critical for serverless)
        producer.flush(timeout=5)

        logging.info(
            f"Order sent to Kafka - Topic: {record_metadata.topic}, "
            f"Partition: {record_metadata.partition}, "
            f"Offset: {record_metadata.offset}"
        )
        return True

    except KafkaError as e:
        logging.error(f"Kafka error sending order: {e}")
        return False
    except Exception as e:
        logging.error(f"Unexpected error sending order to Kafka: {e}")
        return False


def close_kafka_producer():
    """Close Kafka producer connection."""
    global _kafka_producer
    if _kafka_producer is not None:
        _kafka_producer.close()
        _kafka_producer = None
        logging.info("Kafka producer closed")


