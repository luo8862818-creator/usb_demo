import threading
import paho.mqtt.client as mqtt


def connect_mqtt(config):

    client = mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2
    )

    client.username_pw_set(
        config["username"],
        config["password"]
    )

    connected_event = threading.Event()

    def on_connect(client, userdata, flags, reason_code, properties):
        print(f"MQTT 连接结果：{reason_code}")

        if reason_code == 0:
            connected_event.set()

    client.on_connect = on_connect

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