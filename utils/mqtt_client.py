import queue
import threading
import time

import paho.mqtt.client as mqtt


def connect_mqtt(config):

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2
    )

    client.username_pw_set(
        config["username"],
        config["password"]
    )

    # 1. 创建统一的数据存储
    userdata = {
        "messages": queue.Queue(),
        "subacks": queue.Queue()
    }

    client.user_data_set(userdata)

    connected_event = threading.Event()

    # 2. MQTT 连接回调
    def on_connect(client, userdata, flags, reason_code, properties):

        print(f"MQTT 连接结果：{reason_code}")

        if reason_code == 0:
            connected_event.set()

    # 3. MQTT 消息回调
    def on_message(client, userdata, msg):

        userdata["messages"].put({
            "topic": msg.topic,
            "payload": msg.payload.decode(
                "utf-8",
                errors="replace"
            ),
            "received_at": time.monotonic()
        })

    # 4. MQTT 订阅确认回调
    def on_subscribe(
        client,
        userdata,
        mid,
        reason_code_list,
        properties
    ):

        userdata["subacks"].put({
            "mid": mid,
            "reason_codes": reason_code_list
        })

    # 5. 统一注册回调
    client.on_connect = on_connect
    client.on_message = on_message
    client.on_subscribe = on_subscribe

    # 6. 连接 MQTT
    client.connect(
        config["host"],
        config["port"],
        keepalive=config["keepalive"]
    )

    client.loop_start()

    if not connected_event.wait(timeout=10):

        client.loop_stop()
        client.disconnect()

        raise TimeoutError("MQTT 连接失败")

    return client

def subscribe_topic(client, topic, timeout=10):

    subscribed_event = threading.Event()

    def on_subscribe(client, userdata, mid, reason_code_list, properties):
        print(f"订阅结果：{reason_code_list}")

        if reason_code_list and all(
            not code.is_failure for code in reason_code_list
        ):
            subscribed_event.set()

    client.on_subscribe = on_subscribe

    result, mid = client.subscribe(topic, qos=0)

    if result != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError("订阅请求提交失败")

    if not subscribed_event.wait(timeout):
        raise TimeoutError(f"订阅主题超时：{topic}")

    return True




def subscribe_and_wait(client, topic, timeout=10):

    userdata = client.user_data_get()

    subacks = userdata["subacks"]

    # 1. 发送订阅请求
    result, mid = client.subscribe(topic, qos=0)

    if result != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError("订阅请求提交失败")

    print(f"订阅请求已提交，MID：{mid}")

    # 2. 设置超时时间
    deadline = time.monotonic() + timeout

    # 3. 等待订阅确认
    while time.monotonic() < deadline:

        remaining = deadline - time.monotonic()

        try:

            ack = subacks.get(timeout=remaining)

        except queue.Empty:

            raise TimeoutError(
                f"等待 SUBACK 超时：{topic}"
            )

        # 4. 匹配 MID
        if ack["mid"] != mid:
            continue

        # 5. 判断订阅结果
        reason_codes = ack["reason_codes"]

        if not reason_codes or any(
            code.is_failure for code in reason_codes
        ):

            raise RuntimeError(
                f"Broker 拒绝订阅：{reason_codes}"
            )

        print(f"订阅成功：{topic}")

        return True

    raise TimeoutError(f"等待 SUBACK 超时：{topic}")