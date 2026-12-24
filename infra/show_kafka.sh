#!/usr/bin/env bash
# Kafka snapshot for the README screenshot: topics, message counts, consumer-group lag, one real event.
# Run with the stack up and some traffic fired:  bash infra/show_kafka.sh
docker ps --format '{{.Names}}' | grep -qx kafka || { echo "kafka container is not running: docker compose up -d"; exit 1; }
K="docker exec kafka /opt/kafka/bin"
B="--bootstrap-server localhost:9092"

echo "== Topics (partitions, replication, retention)"
$K/kafka-topics.sh $B --describe 2>/dev/null | grep PartitionCount | sed -E 's/TopicId: [^ ]+ //'

echo; echo "== Messages per topic (sum of partition end offsets)"
for t in events.raw events.canonical cluster.verdicts events.dlq; do
  n=$($K/kafka-get-offsets.sh $B --topic $t 2>/dev/null | awk -F: '{s+=$3} END{print s+0}')
  printf '%-18s %s\n' "$t" "$n"
done

echo; echo "== Consumer groups (LAG 0 means the consumer is caught up)"
first=1
for g in sentinel-engine sentinel-api; do
  out=$($K/kafka-consumer-groups.sh $B --describe --group $g 2>/dev/null)
  if [ "$first" = 1 ]; then echo "$out" | grep "^GROUP"; first=0; fi
  echo "$out" | grep "^$g"
done

echo; echo "== Latest flagged-cluster event on cluster.verdicts (trimmed)"
$K/kafka-console-consumer.sh $B --topic cluster.verdicts --from-beginning --timeout-ms 4000 2>/dev/null \
  | tail -1 | jq -c '{cluster_id, size, risk_score, shared_identifiers}' 2>/dev/null \
  || echo "(no event yet, or jq missing: sudo apt install -y jq)"
