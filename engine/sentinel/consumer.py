"""Kafka runner: events.raw -> events.canonical / cluster.verdicts / events.dlq.

Run from engine/:  python -m sentinel.consumer
Env: KAFKA_BROKERS (default localhost:9092), RISK_THRESHOLD (default 60)
"""
import os

from confluent_kafka import Consumer, Producer

from sentinel.processor import Processor


def main() -> None:
    brokers = os.environ.get("KAFKA_BROKERS", "localhost:9092")
    threshold = float(os.environ.get("RISK_THRESHOLD", "60"))
    consumer = Consumer({
        "bootstrap.servers": brokers,
        "group.id": "sentinel-engine",
        "auto.offset.reset": "earliest",
        "enable.auto.commit": False,
    })
    producer = Producer({"bootstrap.servers": brokers, "enable.idempotence": True})
    consumer.subscribe(["events.raw"])
    proc = Processor(threshold=threshold)
    print(f"engine up: brokers={brokers} threshold={threshold}", flush=True)
    try:
        while True:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                print("kafka error:", msg.error(), flush=True)
                continue
            for out in proc.handle(msg.value().decode("utf-8")):
                producer.produce(out.topic, key=out.key, value=out.value)
                if out.topic == "cluster.verdicts":
                    print("VERDICT", out.value[:200], flush=True)
            producer.poll(0)
            consumer.commit(message=msg, asynchronous=False)
    except KeyboardInterrupt:
        pass
    finally:
        producer.flush(10)
        consumer.close()


if __name__ == "__main__":
    main()
