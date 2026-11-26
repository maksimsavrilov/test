import json
from datetime import datetime

from pyflink.common import Types
from pyflink.common.time import Duration
from pyflink.common.watermark_strategy import WatermarkStrategy
from pyflink.datastream import StreamExecutionEnvironment
from pyflink.datastream.connectors.kafka import (
    KafkaSource,
    KafkaOffsetsInitializer,
)
from pyflink.common.serialization import SimpleStringSchema
from pyflink.datastream.functions import KeyedProcessFunction
from pyflink.datastream.state import ValueStateDescriptor
from pyflink.common.watermark_strategy import TimestampAssigner


def parse_event(raw: str) -> dict:
    event = json.loads(raw)
    event["event_time_ms"] = int(
        datetime.fromisoformat(
            event["event_time"].replace("Z", "+00:00")
        ).timestamp() * 1000
    )
    return event

class EventTimestampAssigner(TimestampAssigner):

    def extract_timestamp(self, event, record_timestamp):
        return event["event_time_ms"]

class OrderProcessor(KeyedProcessFunction):

    def open(self, runtime_context):
        self.created_at = runtime_context.get_state(
            ValueStateDescriptor("created_at", Types.LONG())
        )
        self.paid = runtime_context.get_state(
            ValueStateDescriptor("paid", Types.BOOLEAN())
        )

    def process_element(self, event, ctx):
        timer_service = ctx.timer_service()

        event_type = event["event_type"]

        if event_type == "paid":
            if self.created_at.value() is None:
                # Payment arrived before order creation.
                self.paid.update(True)
                yield f'{event["order_id"]}: payment received before creation'
            else:
                timer_service.delete_event_time_timer(
                    self.created_at.value() + 10 * 60 * 1000
                )
                yield f'{event["order_id"]}: PAID'

                self.created_at.clear()
                self.paid.clear()

        elif event_type == "created":
            if self.paid.value():
                # Payment was already received.
                yield f'{event["order_id"]}: PAID (out-of-order events)'
                self.paid.clear()
            else:
                created_at = event["event_time_ms"]
                self.created_at.update(created_at)

                timer_service.register_event_time_timer(
                    created_at + 10 * 60 * 1000
                )

                yield f'{event["order_id"]}: CREATED, waiting for payment'

    def on_timer(self, timestamp, ctx):
        if self.created_at.value() is not None and not self.paid.value():
            yield f'{ctx.get_current_key()}: PAYMENT_TIMEOUT'

            self.created_at.clear()
            self.paid.clear()


env = StreamExecutionEnvironment.get_execution_environment()
env.set_parallelism(1)

source = (
    KafkaSource.builder()
    .set_bootstrap_servers("redpanda:9092")
    .set_topics("orders")
    .set_group_id("flink-order-processor")
    .set_starting_offsets(KafkaOffsetsInitializer.latest())
    .set_value_only_deserializer(SimpleStringSchema())
    .build()
)

raw_stream = env.from_source(
    source,
    WatermarkStrategy.no_watermarks(),
    "orders-source",
)

events = raw_stream.map(parse_event)

watermark_strategy = (
    WatermarkStrategy
    .for_bounded_out_of_orderness(Duration.of_seconds(120))
    .with_timestamp_assigner(EventTimestampAssigner())
)

#watermark_strategy = (
#    WatermarkStrategy
#    .for_bounded_out_of_orderness(Duration.of_seconds(120))
#    .with_timestamp_assigner(
#        lambda event, timestamp: event["event_time_ms"]
#    )
#)

events = events.assign_timestamps_and_watermarks(watermark_strategy)

processed = (
    events
    .key_by(lambda event: event["order_id"])
    .process(OrderProcessor(), output_type=Types.STRING())
)

processed.print()

env.execute("order-state-processor")

