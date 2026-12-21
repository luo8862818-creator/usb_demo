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
        target = f"网关 {gateway['usbmac']}，目标设备 {device['mac']}"
        logger.info(f"开始连接测试，{target}，启动回执超时 {timeout} 秒")

        # 2. 先订阅响应和数据主题，再清空历史消息
        response_queue = get_topic_queue(mqtt_client, response_topic)
        data_queue = get_topic_queue(mqtt_client, data_topic)

        for topic in (response_topic, data_topic):
            logger.info(f"准备订阅 {topic}，超时 10 秒")
            try:
                subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
            except Exception:
                logger.exception(f"订阅异常，{target}，主题 {topic}")
                raise
            if not subscribed:
                logger.error(f"订阅失败，{target}，主题 {topic}，预期成功，实际返回 {subscribed!r}")
            assert subscribed, f"订阅失败：{topic}"
            logger.info(f"订阅成功，{target}，主题 {topic}")

        logger.info(f"准备清理历史消息，响应队列 {response_queue.qsize()} 条，数据队列 {data_queue.qsize()} 条")
        clear_queue(response_queue)
        clear_queue(data_queue)
        logger.info(f"历史消息清理完成，响应队列剩余 {response_queue.qsize()} 条，数据队列剩余 {data_queue.qsize()} 条")

        # 3. 启停共用同一个 taskId。复制整条指令，避免修改原指令中的 action。
        start_payload = ConnectClient.build_payload(gateway, device, "bcgstart")
        stop_payload = deepcopy(start_payload)
        stop_payload["data"]["action"] = "bcgstop"
        task = f"{target}，taskId={start_payload['taskId']}"
        logger.info(f"bcgstart 和 bcgstop 指令准备完成，{task}")

        # 4. 下发连接指令，记录发送时间，以便接收早于回执到达的数据
        start_sent_at = time.monotonic()
        start_sent = ConnectClient.publish_command(mqtt_client, downlink_topic, start_payload)
        assert start_sent, "连接指令发布失败"

        try:
            # 5. 连接成功后连续验证波形，保留等待回执期间收到的数据
            connected_at = ConnectClient.wait_response(response_queue, start_payload, timeout)
            logger.info(f"设备连接成功，{task}，启动回执耗时 {connected_at - start_sent_at:.2f} 秒，开始连续验证波形")
            ConnectClient.check_waveform(
                data_queue, start_sent_at, connected_at, gateway, device, self.CONFIG["waveform"]
            )
            logger.info(f"上报间隔、每次上报帧数及帧结构验证通过，{task}，准备断开连接")
        except Exception:
            logger.exception(f"连接或波形校验失败，{task}，将下发 bcgstop 清理连接")
            raise
        finally:
            # 6. 即使连接回执丢失或数据超时，也尝试停止采集
            logger.info(f"准备下发 bcgstop，{task}，数据队列剩余 {data_queue.qsize()} 包")
            stop_sent_at = time.monotonic()
            stop_sent = ConnectClient.publish_command(mqtt_client, downlink_topic, stop_payload)
            assert stop_sent, "停止指令发布失败"
            stopped_at = ConnectClient.wait_response(response_queue, stop_payload, timeout=15)
            logger.info(f"bcgstop 回执验证通过，{task}，耗时 {stopped_at - stop_sent_at:.2f} 秒")

        # 7. 已确认 bcgstop 回执成功，再检查目标设备是否停止上报
        logger.info(f"断开后监听 {data_topic} 10 秒，{task}，预期收到目标设备数据 0 包")
        try:
            extra_packet = ConnectClient.wait_data(data_queue, stopped_at, 10, gateway, device)
            assert extra_packet is None, (
                f"断开后 {extra_packet[0] - stopped_at:.2f} 秒仍收到目标设备波形：{extra_packet[1]}"
            )
        except Exception:
            logger.exception(f"断开后停止上报校验失败，{task}，主题 {data_topic}")
            raise
        logger.info(f"连接测试通过，{task}，bcgstop 成功，断开后 10 秒收到目标设备数据 0 包")
