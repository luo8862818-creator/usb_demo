import queue
import time as time_module

from src.mqtt_client import subscribe_topic


def test_mqtt_connect(mqtt_client):

    assert mqtt_client.is_connected()


def test_mqtt_subscribe(mqtt_client):

    topic = "VS/UPLINK/GE/BROADCAST/4851FFFFFF01"

    result, mid = mqtt_client.subscribe(topic)

    assert result == 0



def test_mqtt_broadcast_interval(mqtt_client):

    # 1. 指定广播主题
    topic = "VS/UPLINK/GE/BROADCAST/4851FFFFFF01"

    # 2. 创建消息队列
    messages = queue.Queue()

    # 3. 注册 MQTT 消息回调
    def on_message(client, userdata, msg):

        # 记录接收时间
        received_at = time_module.monotonic()

        # 记录消息
        messages.put({
            "received_at": received_at,
            "topic": msg.topic,
            "payload": msg.payload.decode("utf-8", errors="replace")
        })

    mqtt_client.on_message = on_message

    # 4. 订阅主题
    subscribe_topic(mqtt_client, topic)

    print("\n开始监听广播数据，目标：20 条")

    # 5. 等待接收 20 条消息
    records = []

    deadline = time_module.monotonic() + 60

    while len(records) < 20:

        remaining = deadline - time_module.monotonic()

        if remaining <= 0:
            break

        try:
            message = messages.get(timeout=remaining)
            records.append(message)

            print(f"收到第 {len(records)} 条广播")

        except queue.Empty:
            break

    # 6. 判断是否收到 20 条消息
    assert len(records) == 20, (
        f"广播数据接收不足，预期20条，实际收到{len(records)}条"
    )

    # 7. 计算相邻消息的时间间隔
    intervals = []

    for i in range(1, len(records)):

        interval = (
            records[i]["received_at"]
            - records[i - 1]["received_at"]
        )

        intervals.append(interval)

    # 8. 输出时间间隔
    print("\n广播接收间隔：")

    for i, interval in enumerate(intervals, start=1):
        print(f"第 {i} 个间隔：{interval:.3f} 秒")

    # 9. 判断是否约为 1 秒
    for interval in intervals:

        assert 0.5 <= interval <= 1.2, (
            f"广播间隔异常：{interval:.3f} 秒，预期约为1秒"
        )