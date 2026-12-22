import time
from copy import deepcopy

from config_loader import load_yaml
from utils.gateway_4g.connect_client import ConnectClient
from utils.gateway_4g.connect_distance import check_first_report, wait_connection
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue


class Test4GConnectDistance:
    CONFIG = load_yaml("gateway_4g/connect.yaml")
    DISTANCE = load_yaml("gateway_4g/connect_distance.yaml")

    def test_bcg_connect_distance(self, mqtt_client):
        gateway = self.CONFIG["gateway"]
        device = self.CONFIG["device"]
        timeout = self.DISTANCE["connect_timeout"]
        delay = self.DISTANCE["retry_delay"]
        target = f"网关 {gateway['usbmac']}，目标设备 {device['mac']}"
        downlink = gateway["downlink_topic"]
        logger.info(f"开始距离测试，{target}，每轮等待 {timeout} 秒，停止后 {delay} 秒重试，次数不限")

        # 在首轮下发前完成订阅，重试期间保持监听。
        responses = get_topic_queue(mqtt_client, gateway["response_topic"])
        reports = get_topic_queue(mqtt_client, gateway["data_topic"])
        for topic in (gateway["response_topic"], gateway["data_topic"]):
            logger.info(f"准备订阅 {topic}，{target}，超时 10 秒")
            try:
                subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
                assert subscribed, f"订阅失败，预期成功，实际 {subscribed!r}"
            except Exception:
                logger.exception(f"订阅失败，{target}，主题 {topic}")
                raise
            logger.info(f"订阅成功，{target}，主题 {topic}")

        attempt = 0
        while True:
            attempt += 1
            # 每轮使用新任务，同一轮启停共用 taskId，避免上一轮回执干扰。
            start = ConnectClient.build_payload(gateway, device, "bcgstart")
            stop = deepcopy(start)
            stop["data"]["action"] = "bcgstop"
            task = f"{target}，第 {attempt} 次连接，taskId={start['taskId']}"
            logger.info(f"{task}，清理历史响应 {responses.qsize()} 条、数据 {reports.qsize()} 包")
            clear_queue(responses)
            clear_queue(reports)
            logger.info(f"{task}，准备下发 bcgstart，主题 {downlink}")
            sent_at = time.monotonic()
            sent = ConnectClient.publish_command(mqtt_client, downlink, start)
            assert sent, f"{task}，bcgstart 发布失败"

            try:
                connected_at = wait_connection(responses, start, sent_at, timeout)
                if connected_at is not None:
                    logger.info(f"{task}，连接耗时 {connected_at - sent_at:.2f} 秒，开始验证首包")
                    check_first_report(reports, sent_at, gateway, device, self.CONFIG["waveform"])
            except KeyboardInterrupt:
                logger.warning(f"{task}，手动中止，准备停止连接")
                raise
            except Exception:
                logger.exception(f"{task}，连接处理或首包校验异常，停止测试")
                raise
            finally:
                # 超时、首包校验结束或手动中断均尝试停止，不再叠加停止回执等待时间。
                logger.info(f"{task}，下发 bcgstop，主题 {downlink}")
                stopped = ConnectClient.publish_command(mqtt_client, downlink, stop)

            assert stopped, f"{task}，bcgstop 发布失败"
            if connected_at is not None:
                logger.info(f"距离测试通过，{task}，重试 {attempt - 1} 次，首包验证通过，已发布 bcgstop")
                return

            logger.info(f"{task}，连接超时，已发布 bcgstop，等待 {delay} 秒后重试")
            time.sleep(delay)
