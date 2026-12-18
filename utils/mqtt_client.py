import json
import queue
import threading
import time

import paho.mqtt.client as mqtt

from utils.logger import logger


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
        "messages": {},
        "subacks": queue.Queue()
    }

    client.user_data_set(userdata)

    connected_event = threading.Event()

    # 2. MQTT 连接回调
    def on_connect(client, userdata, flags, reason_code, properties):

        logger.debug(f"MQTT 连接结果：{reason_code}")

        if reason_code == 0:
            connected_event.set()

    # 3. MQTT 消息回调
    def on_message(client, userdata, msg):

        received_topic = msg.topic

        messages = userdata["messages"]

        message = {
            "topic": received_topic,
            "payload": msg.payload.decode(
                "utf-8",
                errors="replace"
            ),
            "received_at": time.monotonic()
        }

        for subscribe_topic, message_queue in messages.items():

            if mqtt.topic_matches_sub(
                    subscribe_topic,
                    received_topic
            ):
                message_queue.put(message)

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





def subscribe_and_wait(client, topic, timeout=10):
    userdata = client.user_data_get()

    subacks = userdata["subacks"]

    # 1. 发送订阅请求
    result, mid = client.subscribe(topic, qos=0)

    if result != mqtt.MQTT_ERR_SUCCESS:
        raise RuntimeError("订阅请求提交失败")

    logger.debug(f"订阅请求已提交，MID：{mid}")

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

        logger.debug(f"订阅成功：{topic}")

        return True

    raise TimeoutError(f"等待 SUBACK 超时：{topic}")


def get_topic_queue(client, topic):

    userdata = client.user_data_get()

    messages = userdata["messages"]

    if topic not in messages:

        messages[topic] = queue.Queue()

    return messages[topic]



def publish_message(client, topic, payload):


    logger.info(f"准备下发 MQTT 指令：{topic}")

    # 1. 将字典转换成 JSON 字符串
    message = json.dumps(
        payload,
        ensure_ascii=False
    )

    logger.debug(f"下发 Payload：{message}")

    # 2. 发送 MQTT 消息
    result = client.publish(
        topic,
        message,
        qos=0
    )

    # 3. 检查是否成功提交
    if result.rc != mqtt.MQTT_ERR_SUCCESS:

        logger.error("MQTT 指令发送失败")

        raise RuntimeError("MQTT 指令发送失败")

    # 4. 等待客户端完成发送
    result.wait_for_publish(timeout=5)

    if not result.is_published():

        raise TimeoutError("MQTT 消息发送超时")

    logger.info("MQTT 指令发送完成")

    return True