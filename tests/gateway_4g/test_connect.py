import time
from copy import deepcopy

from config_loader import load_yaml
from utils.gateway_4g.connect_client import ConnectClient
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue


class Test4GConnect:
    CONFIG = load_yaml("gateway_4g/connect.yaml")

    def test_bcg_connect_disconnect(self, mqtt_client):
        # 1. 读取网关和设备配置
        gateway = self.CONFIG["gateway"]
        device = self.CONFIG["device"]
        downlink_topic = gateway["downlink_topic"]
        response_topic = gateway["response_topic"]
        data_topic = gateway["data_topic"]
        timeout = gateway["timeout"]

        # 2. 先订阅响应和数据主题，再清空历史消息
        response_queue = get_topic_queue(mqtt_client, response_topic)
        data_queue = get_topic_queue(mqtt_client, data_topic)

        for topic in (response_topic, data_topic):
            subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
            assert subscribed, f"订阅失败：{topic}"

        clear_queue(response_queue)
        clear_queue(data_queue)

        # 3. 启停共用同一个 taskId。复制整条指令，避免修改原指令中的 action。
        start_payload = ConnectClient.build_payload(gateway, device, "bcgstart")
        stop_payload = deepcopy(start_payload)
        stop_payload["data"]["action"] = "bcgstop"

        # 4. 下发连接指令，记录发送时间，以便接收早于回执到达的数据
        start_sent_at = time.monotonic()
        start_sent = ConnectClient.publish_command(mqtt_client, downlink_topic, start_payload)
        assert start_sent, "连接指令发布失败"

        try:
            # 5. 确认连接成功并获取第一包波形数据
            ConnectClient.wait_response(response_queue, start_payload, timeout)
            logger.info("设备连接成功，等待首包数据")

            first_packet = ConnectClient.wait_data(data_queue, start_sent_at, timeout)
            assert first_packet is not None, f"{timeout} 秒内未收到波形数据"
            logger.info(f"收到首包数据（前 200 个字符）：{first_packet[:200]}")
        finally:
            # 6. 即使连接回执丢失或数据超时，也尝试停止采集
            logger.info(f"停止前数据队列中还有 {data_queue.qsize()} 包消息")
            stop_sent = ConnectClient.publish_command(mqtt_client, downlink_topic, stop_payload)
            assert stop_sent, "停止指令发布失败"
            stopped_at = ConnectClient.wait_response(response_queue, stop_payload, timeout=15)

        # 7. 从收到停止回执开始，检查 10 秒内是否还有数据
        extra_packet = ConnectClient.wait_data(data_queue, stopped_at, timeout=10)
        assert extra_packet is None, f"停止后仍收到数据：{extra_packet[:200]}"
        logger.info("停止成功，10 秒内未再收到数据")
