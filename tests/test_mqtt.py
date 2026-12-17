import queue

import time

import pytest

from utils.device import filter_devices


class TestMqtt:

    @pytest.fixture(autouse=True)
    def setup(self, mqtt_client):
        self.client = mqtt_client

    def test_connect(self):
        assert self.client.is_connected()

    def test_subscribe(self, mqtt_topic):
        print(f"测试主题：{mqtt_topic}")

        assert mqtt_topic is not None

    def test_receive(self):
        assert self.client.is_connected()

    def test_mqtt_port(self, mqtt_port):
        print(f"当前测试端口：{mqtt_port}")

        assert mqtt_port > 0




class TestBroadcast:

    def test_receive_target_device(self, mqtt_client):

        topic = "VS/UPLINK/GE/BROADCAST/4851FFFFFF01"

        target_mac = [
            "C4D106FFFF15",
            "4852FF000022"
        ]

        # 1. 创建消息队列
        messages = queue.Queue()

        # 2. 定义 MQTT 消息回调
        def on_message(client, userdata, msg):

            messages.put({
                "topic": msg.topic,
                "payload": msg.payload.decode(
                    "utf-8",
                    errors="replace"
                ),
                "received_at": time.monotonic()
            })

        # 保存原来的回调
        old_callback = mqtt_client.on_message

        try:
            # 3. 设置消息回调
            mqtt_client.on_message = on_message

            # 4. 订阅主题
            result, mid = mqtt_client.subscribe(topic)

            assert result == 0, "MQTT 订阅请求失败"

            print(f"\n开始监听：{topic}")

            # 5. 等待目标设备数据
            deadline = time.monotonic() + 30

            matched_devices = []

            while time.monotonic() < deadline:

                remaining = deadline - time.monotonic()

                try:
                    message = messages.get(
                        timeout=min(remaining, 1)
                    )

                except queue.Empty:
                    continue

                # 6. 解析并过滤 MAC
                devices = filter_devices(
                    message["payload"],
                    target_mac
                )

                if devices:
                    matched_devices.extend(devices)

                    for device in devices:
                        print(
                            f"收到目标设备：{device['mac']}"
                        )

                # 两个目标设备都收到数据就结束
                received_macs = {
                    device["mac"].replace(":", "").upper()
                    for device in matched_devices
                }

                if set(target_mac).issubset(received_macs):
                    break

            # 7. 断言
            received_macs = {
                device["mac"].replace(":", "").upper()
                for device in matched_devices
            }

            for mac in target_mac:
                assert mac in received_macs, (
                    f"未收到目标设备广播：{mac}"
                )

            print("\n两个目标设备均已收到广播")

        finally:
            # 8. 恢复原来的回调
            mqtt_client.on_message = old_callback

            # 取消本次订阅
            mqtt_client.unsubscribe(topic)