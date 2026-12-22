import time

from config_loader import load_yaml
from utils.gateway_4g.broadcast_stats import analyze_broadcast, collect_packets, log_report
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue


class Test4GBroadcast:
    CONFIG = load_yaml("gateway_4g/broadcast.yaml")

    def test_receive_broadcast(self, mqtt_client):
        topic = self.CONFIG["gateway"]["broadcast_topic"]
        timing = self.CONFIG["broadcast"]["timing"]
        duration = timing["listen_duration"]
        messages = get_topic_queue(mqtt_client, topic)

        logger.info(f"间隔测试订阅 {topic}，等待确认最多 10 秒")
        subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
        if not subscribed:
            logger.error(f"间隔测试订阅失败，主题 {topic}，未收到成功确认")
        assert subscribed, f"广播主题订阅失败：{topic}"

        # 只使用接收时间计算间隔，设备内容由独立的数量用例统计。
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
        log_report(report, timing)
        logger.info(f"间隔测试结束，主题 {topic}，收到 {len(packets)} 包，异常 {report.errors}")
        assert not report.errors, "；".join(report.errors)
