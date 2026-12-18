import json
import time

from config_loader import load_yaml
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue, wait_message
from utils.ota import OtaParser, OtaMonitor, OtaState


class TestOta:
    CONFIG = load_yaml("devices.yaml")["ota"]



    def test_build_ota_payload(self):
        gateway = self.CONFIG["gateway"]

        device = self.CONFIG["devices"][0]

        payload = OtaParser.build_payload(
            gateway,
            device
        )

        logger.info(f'组装的信息是什么：{payload}')

        logger.info(f"生成 OTA taskId：{payload['taskId']}")

        logger.info(f"升级目标：{payload['target']}")

        logger.info(f"升级设备：{payload['device']}")

        assert payload["taskId"]

        assert payload["usbmac"] == gateway["usbmac"]

        assert payload["target"] in ["SM02", "SC02"]

        assert payload["url"].startswith("http")

    # sc02OTA升级
    def test_publish_ota(self, mqtt_client):

        # 1. 获取配置
        gateway = self.CONFIG["gateway"]

        device = self.CONFIG["devices"][1]

        downlink_topic = gateway["downlink_topic"]

        response_topic = gateway["response_topic"]

        timeout = gateway["timeout"]

        logger.info("=" * 50)
        logger.info("开始 OTA 测试")

        # 2. 获取消息队列
        messages = get_topic_queue(
            mqtt_client,
            response_topic
        )

        # 3. 清理历史消息
        clear_queue(messages)

        # 4. 订阅响应主题
        result = subscribe_and_wait(
            mqtt_client,
            response_topic,
            timeout=10
        )

        assert result is True, "OTA 响应主题订阅失败"

        logger.info("OTA 响应主题订阅成功")

        # 5. 组装 OTA Payload
        payload = OtaParser.build_payload(
            gateway,
            device
        )

        task_id = payload["taskId"]

        target = payload["target"]

        monitor = OtaMonitor(target)

        logger.info(f"taskId：{task_id}")
        logger.info(f"升级目标：{target}")

        # 6. 发布 OTA 指令
        info = mqtt_client.publish(
            downlink_topic,
            json.dumps(payload, ensure_ascii=False),
            qos=1
        )

        logger.info(f'发送升级指令：{json.dumps(payload, ensure_ascii=False)}')

        assert info.rc == 0, "OTA 指令发布失败"

        logger.info(f"OTA 指令发布成功，MID：{info.mid}")

        # 7. 开始监听
        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                logger.warning("OTA 响应等待超时")
                break

            # 8. JSON 解析
            try:
                data = json.loads(message["payload"])

            except json.JSONDecodeError:

                logger.error(
                    f"收到非法 JSON：{message['payload']}"
                )

                continue

            # 9. 匹配 taskId
            if not OtaParser.match_task(data, task_id):
                logger.warning(
                    f"忽略其他任务：{data.get('taskId')}"
                )

                continue

            # 10. 匹配设备 MAC
            if target != "GE":

                target_mac = device["device"][0]["mac"]

                response_mac = data.get("mac")

                msg_type = data.get("msgType")

                download_percent = data.get("downloadPercent")

                transfer_percent = data.get("transferPercent")

                # 固件下载阶段：不需要 MAC
                if download_percent is not None and transfer_percent is None:

                    logger.debug(
                        f"收到网关固件下载进度：{download_percent}"
                    )

                # 蓝牙传输阶段：必须匹配 MAC
                elif transfer_percent is not None:

                    if not response_mac:
                        logger.warning(
                            f"蓝牙传输消息缺少 MAC：{data}"
                        )

                        continue

                    if not OtaParser.match_device(data, target_mac):
                        logger.warning(
                            f"忽略其他设备：{response_mac}"
                        )

                        continue

                # 最终结果：如果有 MAC，就进行匹配
                elif msg_type == "result" and response_mac:

                    if not OtaParser.match_device(data, target_mac):
                        logger.warning(
                            f"忽略其他设备最终结果：{response_mac}"
                        )

                        continue

            # 11. 解析 OTA 数据
            ota_data = OtaParser.parse(data)

            logger.info(f"收到 OTA 消息：{ota_data}")

            # 12. 处理进度消息
            if ota_data["msg_type"] == "progress":

                # 下载进度
                download = OtaParser.parse_percent(
                    ota_data["download_percent"]
                )

                if download is not None:

                    changed = monitor.update_download(download)

                    if changed:
                        logger.info(f"下载进度：{download}%")

                # 传输进度
                transfer = OtaParser.parse_percent(
                    ota_data["transfer_percent"]
                )

                if transfer is not None:
                    monitor.update_transfer(transfer)

                    logger.info(
                        f"传输进度：{transfer}%"
                    )

                logger.info(
                    f"当前 OTA 状态：{monitor.state.name}"
                )

            # 13. 处理最终结果
            elif ota_data["msg_type"] == "result":

                state = monitor.update_result(data)

                logger.info(
                    f"OTA 最终状态：{state.name}"
                )

                break

            else:

                logger.warning(
                    f"未知 OTA 消息类型：{ota_data['msg_type']}"
                )

        # 14. 判断是否超时
        if monitor.state not in (
                OtaState.COMPLETED,
                OtaState.DOWNLOAD_FAILED,
                OtaState.TRANSFER_FAILED,
                OtaState.INVALID
        ):
            monitor.state = OtaState.TIMEOUT

        # 15. 最终结果
        logger.info("=" * 50)

        logger.info(
            f"OTA 最终状态：{monitor.state.value}"
        )

        # 16. 最终断言
        assert monitor.state == OtaState.COMPLETED, (
            f"OTA 测试失败：{monitor.state.value}"
        )

        logger.info("OTA 自动化测试通过")
