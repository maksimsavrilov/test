#simple out of order event
ts=$(date -u +%Y-%m-%dT%H:%M:%SZ)

printf '%s\n' \
"{\"order_id\":\"o-2001\",\"event_type\":\"paid\",\"event_time\":\"$ts\"}" \
"{\"order_id\":\"o-2001\",\"event_type\":\"created\",\"event_time\":\"$ts\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders

#out of order enent breaking watermark
created=$(date -u +%Y-%m-%dT%H:%M:%SZ)
advance=$(date -u -d "$created + 13 minutes" +%Y-%m-%dT%H:%M:%SZ)

printf '%s\n' \
"{\"order_id\":\"o-2002\",\"event_type\":\"created\",\"event_time\":\"$created\"}" \
"{\"order_id\":\"watermark-advancer\",\"event_type\":\"heartbeat\",\"event_time\":\"$advance\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders

