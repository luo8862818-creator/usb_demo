from config_loader import load_yaml
from utils.gateway_4g.broadcast_count import collect_device_counts
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue


class Test4GBroadcastCount:
    CONFIG = load_yaml("gateway_4g/broadcast.yaml")

    def test_broadcast_device_count(self, mqtt_client):
        topic = self.CONFIG["gateway"]["broadcast_topic"]
        broadcast = self.CONFIG["broadcast"]
        duration = broadcast["count_listen_duration"]
        logger.info(f"设备数量统计订阅 {topic}，等待确认最多 10 秒，监听 {duration} 秒")
        messages = get_topic_queue(mqtt_client, topic)
        subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
        if not subscribed:
            logger.error(f"设备数量统计无法启动，主题 {topic} 未收到订阅成功确认")
        assert subscribed, f"广播主题订阅失败：{topic}"

        try:
            # 排除订阅前的旧消息，数量和 MAC 分类仅用于观察。
            clear_queue(messages)
            collect_device_counts(messages, duration, broadcast["mac_prefix"])
        finally:
            # 仅清理本次订阅，连接由 fixture 关闭。
            mqtt_client.unsubscribe(topic)
            clear_queue(messages)
            logger.info(f"设备数量监听结束，已请求退订 {topic} 并清空队列")
