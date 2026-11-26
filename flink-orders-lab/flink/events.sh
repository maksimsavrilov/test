#simple out of order event
created=$(date -u +%Y-%m-%dT%H:%M:%SZ)
paid=$(date -u -d "$created + 1 minutes" +%Y-%m-%dT%H:%M:%SZ)


printf '%s\n' \
"{\"order_id\":\"o-3001\",\"event_type\":\"created\",\"event_time\":\"$created\"}" \
"{\"order_id\":\"o-3001\",\"event_type\":\"paid\",\"event_time\":\"$paid\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders

#out of order enent breaking watermark
created=$(date -u +%Y-%m-%dT%H:%M:%SZ)
advance=$(date -u -d "$created + 13 minutes" +%Y-%m-%dT%H:%M:%SZ)
paid=$(date -u -d "$created + 1 minutes" +%Y-%m-%dT%H:%M:%SZ)

printf '%s\n' \
"{\"order_id\":\"o-3002\",\"event_type\":\"created\",\"event_time\":\"$created\"}" \
"{\"order_id\":\"watermark-advancer\",\"event_type\":\"heartbeat\",\"event_time\":\"$advance\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders

printf '%s\n' \
"{\"order_id\":\"o-3003\",\"event_type\":\"created\",\"event_time\":\"$created\"}" \
"{\"order_id\":\"watermark-advancer\",\"event_type\":\"heartbeat\",\"event_time\":\"$advance\"}" \
"{\"order_id\":\"o-3003\",\"event_type\":\"paid\",\"event_time\":\"$paid\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders

created=$(date -u +%Y-%m-%dT%H:%M:%SZ)
advance=$(date -u -d "$created + 13 minutes" +%Y-%m-%dT%H:%M:%SZ)
paid=$(date -u -d "$created + 1 minutes" +%Y-%m-%dT%H:%M:%SZ)

printf '%s\n' \
"{\"order_id\":\"o-3004\",\"event_type\":\"created\",\"event_time\":\"$created\"}" \
"{\"order_id\":\"watermark-advancer\",\"event_type\":\"heartbeat\",\"event_time\":\"$advance\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders
sleep 3
printf '%s\n' \
"{\"order_id\":\"o-3004\",\"event_type\":\"paid\",\"event_time\":\"$paid\"}" \
| podman exec -i flink-lab-redpanda rpk topic produce orders
