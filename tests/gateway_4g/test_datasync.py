from config_loader import load_yaml
from utils.gateway_4g.datasync_client import DataSyncClient
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue


class Test4GDataSync:
    CONNECT = load_yaml("gateway_4g/connect.yaml")
    CONFIG = load_yaml("gateway_4g/datasync.yaml")

    def test_sleep_data_sync(self, mqtt_client):
        """3.3 2.03 透传睡眠数据，床垫需有可同步的睡眠记录。"""
        gateway = self.CONNECT["gateway"]
        device = self.CONNECT["device"]
        target = f"网关 {gateway['usbmac']}，设备 {device['mac']}"
        logger.info(f"开始测试 2.03 透传睡眠数据，{target}")
        payload = None
        try:
            response_topic = gateway["response_topic"]
            sync_topic = self.CONFIG["sync_topic"].format(usbmac=gateway["usbmac"])
            responses = get_topic_queue(mqtt_client, response_topic)
            packets = get_topic_queue(mqtt_client, sync_topic)
            for topic, messages in ((response_topic, responses), (sync_topic, packets)):
                logger.info(f"订阅 {topic}，{target}，超时 10 秒")
                subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
                assert subscribed, f"订阅 {topic} 预期成功，实际 {subscribed!r}"
                logger.info(f"订阅成功，{topic}，准备清理 {messages.qsize()} 条历史消息")
                clear_queue(messages)
                logger.info(f"{topic} 清理后剩余 {messages.qsize()} 条")

            payload, sent_at = DataSyncClient.send_command(
                mqtt_client, gateway, device, self.CONFIG["timestamps"]
            )
            DataSyncClient.wait_response(responses, payload, gateway["timeout"])
            total = DataSyncClient.check_sync(packets, payload, sent_at, self.CONFIG)
        except Exception:
            logger.exception(f"2.03 透传睡眠数据失败，{target}")
            raise
        finally:
            # 指令已提交时，即使同步回执丢失或数据校验失败，也尝试断开。
            if payload is not None:
                DataSyncClient.disconnect(mqtt_client, responses, gateway, payload)
        logger.info(f"2.03 透传睡眠数据通过，{target}，taskId={payload['taskId']}，共 {total} 条，bcgstop 回执成功")
