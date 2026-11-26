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

    PAYMENT_TIMEOUT_MS = 10 * 60 * 1000

    def open(self, runtime_context):
        self.order_state = runtime_context.get_state(
            ValueStateDescriptor("order_state", Types.STRING())
        )

    def get_state(self):
        raw = self.order_state.value()
        return json.loads(raw) if raw else None

    def set_state(self, state):
        self.order_state.update(json.dumps(state))

    def process_element(self, event, ctx):
        event_type = event["event_type"]
        event_time = event["event_time_ms"]

        state = self.get_state()
        timer_service = ctx.timer_service()

        # Heartbeat only advances the watermark.
        if event_type == "heartbeat":
            return

        if event_type == "created":

            if state is None:
                deadline = event_time + self.PAYMENT_TIMEOUT_MS

                self.set_state({
                    "status": "CREATED",
                    "created_at": event_time,
                    "deadline": deadline
                })

                timer_service.register_event_time_timer(deadline)

                yield f'{event["order_id"]}: CREATED'

            elif state["status"] == "PAYMENT_RECEIVED_EARLY":
                self.set_state({
                    "status": "PAID",
                    "created_at": event_time,
                    "paid_at": state["paid_at"]
                })

                yield f'{event["order_id"]}: PAID (out-of-order)'

            else:
                yield f'{event["order_id"]}: duplicate/ignored created'

        elif event_type == "paid":

            if state is None:
                self.set_state({
                    "status": "PAYMENT_RECEIVED_EARLY",
                    "paid_at": event_time
                })

                yield f'{event["order_id"]}: payment received before creation'

            elif state["status"] == "PAYMENT_RECEIVED_EARLY":
                yield f'{event["order_id"]}: duplicate payment ignored'

            elif state["status"] == "CREATED":
                deadline = state["deadline"]

                timer_service.delete_event_time_timer(deadline)

                if event_time <= deadline:
                    self.set_state({
                        "status": "PAID",
                        "created_at": state["created_at"],
                        "paid_at": event_time
                    })

                    yield f'{event["order_id"]}: PAID'

                else:
                    self.set_state({
                        "status": "PAID_LATE",
                        "created_at": state["created_at"],
                        "paid_at": event_time
                    })

                    yield f'{event["order_id"]}: PAID_LATE'

            elif state["status"] == "PAYMENT_TIMEOUT":
                deadline = state["deadline"]

                if event_time <= deadline:
                    self.set_state({
                        "status": "PAID",
                        "created_at": state["created_at"],
                        "paid_at": event_time
                    })

                    yield f'{event["order_id"]}: PAID (late arrival)'

                else:
                    self.set_state({
                        "status": "PAID_LATE",
                        "created_at": state["created_at"],
                        "paid_at": event_time
                    })

                    yield f'{event["order_id"]}: PAID_LATE'

            else:
                yield f'{event["order_id"]}: duplicate payment ignored'

    def on_timer(self, timestamp, ctx):
        state = self.get_state()

        if (
            state is not None
            and state["status"] == "CREATED"
            and state["deadline"] == timestamp
        ):
            state["status"] = "PAYMENT_TIMEOUT"
            self.set_state(state)

            yield f'{ctx.get_current_key()}: PAYMENT_TIMEOUT'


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

