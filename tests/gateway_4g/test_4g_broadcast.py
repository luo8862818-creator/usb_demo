import json
import queue
import time

from config_loader import load_yaml
from utils.gateway_4g.broadcast_stats import analyze_broadcast, log_report
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue


def collect_packets(messages, start, end):
    """按回调时间取包。到期后继续取出已入队的窗口内消息。"""
    packets = []
    previous_time = None
    while True:
        remaining = max(0, end - time.monotonic())
        try:
            message = messages.get(timeout=remaining)
        except queue.Empty:
            break

        received_at = message["received_at"]
        if received_at > end:
            break
        if received_at >= start:
            packets.append(message)
            packet_number = len(packets)
            if previous_time is None:
                logger.info("收到第 1 包广播数据，开始计算相邻包间隔")
            else:
                interval = received_at - previous_time
                logger.info(
                    f"收到第 {packet_number} 包广播数据，"
                    f"距上一包 {interval:.6f}s（{interval * 1000:.3f}ms）"
                )
            previous_time = received_at

    return packets


class Test4GBroadcast:
    CONFIG = load_yaml("gateway_4g/broadcast.yaml")

    def test_receive_broadcast(self, mqtt_client):
        topic = self.CONFIG["gateway"]["broadcast_topic"]
        timing = self.CONFIG["broadcast"]["timing"]
        duration = timing["listen_duration"]
        messages = get_topic_queue(mqtt_client, topic)

        subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
        assert subscribed, f"广播主题订阅失败：{topic}"

        # 监听时实时打印每包间隔，结束后再解析设备详情。
        try:
            clear_queue(messages)
            logger.info(f"开始监听 {topic}，持续 {duration} 秒")
            start = time.monotonic()
            end = start + duration
            packets = collect_packets(messages, start, end)
        finally:
            # MQTT 连接由 fixture 关闭，这里只清理本用例的订阅。
            mqtt_client.unsubscribe(topic)
            clear_queue(messages)

        timestamps = []
        for packet in packets:
            timestamps.append(packet["received_at"])

        report = analyze_broadcast(timestamps, start, end, timing)
        try:
            self.check_devices(packets)
        except AssertionError as error:
            report.errors.append(str(error))

        log_report(report, timing)
        assert not report.errors, "；".join(report.errors)

    def check_devices(self, packets):
        prefixes = self.CONFIG["broadcast"]["mac_prefix"]
        mattress_prefix = prefixes["mattress"].replace(":", "").upper()
        clothing_prefix = prefixes["clothing"].replace(":", "").upper()

        for message_count, message in enumerate(packets, start=1):
            # JSON解析
            try:
                data = json.loads(message["payload"])
            except json.JSONDecodeError as error:
                raise AssertionError(f"第 {message_count} 包 JSON 解析失败") from error

            # 获取设备列表
            assert isinstance(data, dict), f"第 {message_count} 包应为 JSON 对象"
            devices = data.get("device")
            assert isinstance(devices, list), f"第 {message_count} 包 device 应为列表"
            assert devices, f"第 {message_count} 包设备列表为空，无法检查 MAC 前缀"

            # 分类统计
            mattress_count = 0
            clothing_count = 0
            seen_macs = set()
            duplicates = []

            for device in devices:
                assert isinstance(device, dict), f"第 {message_count} 包设备格式错误"
                mac = device.get("mac")
                assert isinstance(mac, str), f"第 {message_count} 包 MAC 缺失或格式错误"
                normalized_mac = mac.replace(":", "").replace("-", "").upper()

                if normalized_mac.startswith(mattress_prefix):
                    mattress_count += 1
                elif normalized_mac.startswith(clothing_prefix):
                    clothing_count += 1
                else:
                    raise AssertionError(
                        f"第 {message_count} 包 MAC {mac} 前缀不符合要求，"
                        f"只允许 {mattress_prefix} 或 {clothing_prefix}"
                    )

                # 9. 记录同一包内重复出现的 MAC
                if normalized_mac in seen_macs and normalized_mac not in duplicates:
                    duplicates.append(normalized_mac)
                seen_macs.add(normalized_mac)

            # 输出统计
            logger.info("=" * 50)

            logger.info(f"第 {message_count} 包广播设备详情")

            logger.info(f"网关 MAC：{data.get('usbmac')}")

            logger.info(f"本条设备总数：{len(devices)}")

            logger.info(f"C4:D1 智能床垫：{mattress_count} 台")

            logger.info(f"48:52 智能服装：{clothing_count} 台")

            logger.info(f"重复 MAC：{duplicates}")

            # 检查设备字段
            for device in devices:

                logger.debug(
                    f"设备：{device.get('mac')} "
                    f"RSSI：{device.get('rssi')} "
                    f"ADV：{device.get('adv')}"
                )
