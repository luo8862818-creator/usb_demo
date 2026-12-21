import json
import time

import pytest

from config_loader import load_yaml
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue, wait_message
from utils.ota import OtaParser, OtaMonitor, OtaState


class TestOta:
    CONFIG = load_yaml("gateway_4g_wifi/devices.yaml")["ota"]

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

                    changed = monitor.check_download_progress(download)

                    if changed:

                        logger.info(f"下载进度：{download}%")

                    else:

                        logger.debug(f"下载进度重复：{download}%")

                # 传输进度
                transfer = OtaParser.parse_percent(
                    ota_data["transfer_percent"]
                )

                if transfer is not None:

                    changed = monitor.check_transfer_progress(transfer)

                    if changed:

                        logger.info(f"蓝牙传输进度：{transfer}%")

                    else:

                        logger.debug(f"蓝牙传输进度重复：{transfer}%")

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


class TestOtaProgress:

    def test_download_progress_normal(self):
        monitor = OtaMonitor("SC02")

        progress = [
            0, 10, 20, 30, 40,
            50, 60, 70, 80, 90, 100
        ]

        for percent in progress:
            changed = monitor.check_download_progress(percent)

            logger.info(
                f"下载进度：{percent}% 变化：{changed}"
            )

        assert monitor.last_download_percent == 100

    def test_download_progress_repeat(self):
        monitor = OtaMonitor("SC02")

        monitor.check_download_progress(10)

        changed = monitor.check_download_progress(10)

        assert changed is False

        assert monitor.download_history == [10]

    def test_download_progress_regression(self):
        monitor = OtaMonitor("SC02")

        monitor.check_download_progress(50)

        with pytest.raises(AssertionError, match="下载进度倒退"):
            monitor.check_download_progress(30)

    def test_transfer_without_download(self):
        monitor = OtaMonitor("SC02")

        with pytest.raises(
                AssertionError,
                match="固件下载尚未完成"
        ):
            monitor.check_transfer_progress(30)

    def test_transfer_progress_regression(self):
        monitor = OtaMonitor("SC02")

        monitor.check_download_progress(100)

        monitor.check_transfer_progress(50)

        with pytest.raises(AssertionError, match="传输进度倒退"):
            monitor.check_transfer_progress(30)


class TestOtaFailure:
    CONFIG = load_yaml("gateway_4g_wifi/devices.yaml")["ota"]

    def test_download_failed(self):

        monitor = OtaMonitor("SC02")

        data = {
            "taskId": "test-001",
            "target": "SC02",
            "downloadPercent": "50%",
            "result": "0"
        }

        # 判断最终结果
        state = monitor.update_result(data)

        logger.info(f"OTA 最终状态：{state.name}")

        assert state == OtaState.DOWNLOAD_FAILED, (
            f"预期下载失败，实际状态：{state.name}"
        )

        logger.info("OTA 下载失败测试通过")

    def test_transfer_failed(self):
        monitor = OtaMonitor("SC02")

        data = {
            "taskId": "test-002",
            "target": "SC02",
            "downloadPercent": "100%",
            "transferPercent": "70%",
            "result": "0"
        }

        # 判断最终结果
        state = monitor.update_result(data)

        logger.info(f"OTA 最终状态：{state.name}")

        assert state == OtaState.TRANSFER_FAILED, (
            f"预期传输失败，实际状态：{state.name}"
        )

        logger.info("OTA 蓝牙传输失败测试通过")

    def test_ota_timeout(self):
        monitor = OtaMonitor("SC02")

        # 模拟固件下载完成
        monitor.update_download(100)

        # 模拟蓝牙传输到70%
        monitor.update_transfer(70)

        logger.info(f"当前 OTA 状态：{monitor.state.name}")

        # 模拟等待超时，没有收到最终结果
        state = monitor.mark_timeout()

        logger.info(f"OTA 最终状态：{state.name}")

        assert state == OtaState.TIMEOUT, (
            f"预期超时，实际状态：{state.name}"
        )

        logger.info("OTA 超时测试通过")

    def test_duplicate_task_id(self, mqtt_client):

        # 1. 获取配置
        gateway = self.CONFIG["gateway"]
        device = self.CONFIG["devices"][1]

        downlink_topic = gateway["downlink_topic"]
        response_topic = gateway["response_topic"]
        timeout = gateway["timeout"]

        logger.info("=" * 50)
        logger.info("开始测试：OTA 重复 taskId")

        # 2. 获取消息队列
        messages = get_topic_queue(
            mqtt_client,
            response_topic
        )

        # 3. 清理历史消息
        clear_queue(messages)

        # 4. 订阅响应主题
        subscribe_and_wait(
            mqtt_client,
            response_topic,
            timeout=10
        )

        logger.info("OTA 响应主题订阅成功")

        # 5. 生成 OTA Payload
        payload = OtaParser.build_payload(
            gateway,
            device
        )

        task_id = payload["taskId"]

        logger.info(f"taskId：{task_id}")
        logger.info(f"升级目标：{payload['target']}")

        # 6. 第一次下发
        payload_json = json.dumps(
            payload,
            ensure_ascii=False
        )

        logger.info("第一次下发 OTA 指令")

        info = mqtt_client.publish(
            downlink_topic,
            payload_json,
            qos=1
        )

        assert info.rc == 0, "第一次 OTA 指令发布失败"

        logger.info(f"第一次发布成功，MID：{info.mid}")

        # 7. 等待第一次任务出现响应
        deadline = time.monotonic() + 60

        first_response_received = False

        while time.monotonic() < deadline:

            message = wait_message(
                messages,
                timeout=deadline - time.monotonic()
            )

            if message is None:
                break

            try:
                data = json.loads(message["payload"])
            except json.JSONDecodeError:
                logger.warning(f"非法 JSON：{message['payload']}")
                continue

            if not OtaParser.match_task(data, task_id):
                continue

            logger.info(f"第一次任务响应：{data}")

            first_response_received = True
            break

        assert first_response_received, "第一次 OTA 下发后未收到响应"

        # 8. 使用完全相同的 Payload 第二次下发
        logger.info("=" * 50)
        logger.info("开始第二次下发：重复 taskId")
        logger.info(f"重复 taskId：{task_id}")

        info = mqtt_client.publish(
            downlink_topic,
            payload_json,
            qos=1
        )

        assert info.rc == 0, "第二次 OTA 指令发布失败"

        logger.info(f"第二次发布成功，MID：{info.mid}")

        # 9. 持续监听并打印原始响应
        logger.info("开始监听 OTA 响应")

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                logger.warning("OTA 响应监听超时")
                break

            try:
                data = json.loads(message["payload"])

            except json.JSONDecodeError:
                logger.warning(f"非法 JSON：{message['payload']}")
                continue

            if not OtaParser.match_task(data, task_id):
                continue

            logger.info(
                f"收到 OTA 响应：{json.dumps(data, ensure_ascii=False)}"
            )

            # 第一次任务成功结束后，可以结束监听
            if data.get("msgType") == "result" and data.get("result") == "1":
                logger.info("观察到 OTA 成功结果")
                break

        logger.info("=" * 50)
        logger.info("OTA 重复 taskId 测试结束")

    def test_duplicate_task_id_during_transfer(self, mqtt_client):

        # 1. 获取配置
        gateway = self.CONFIG["gateway"]
        device = self.CONFIG["devices"][1]

        downlink_topic = gateway["downlink_topic"]
        response_topic = gateway["response_topic"]
        timeout = gateway["timeout"]

        target_mac = device["device"][0]["mac"]

        logger.info("=" * 50)
        logger.info("开始测试：OTA 传输中重复下发 taskId")

        # 2. 获取消息队列
        messages = get_topic_queue(
            mqtt_client,
            response_topic
        )

        clear_queue(messages)

        # 3. 订阅响应主题
        subscribe_and_wait(
            mqtt_client,
            response_topic,
            timeout=10
        )

        # 4. 生成 OTA Payload
        payload = OtaParser.build_payload(
            gateway,
            device
        )

        task_id = payload["taskId"]

        payload_json = json.dumps(
            payload,
            ensure_ascii=False
        )

        logger.info(f"taskId：{task_id}")
        logger.info(f"升级目标：{payload['target']}")
        logger.info(f"目标设备：{target_mac}")

        # 5. 第一次下发
        logger.info("第一次下发 OTA 指令")

        info = mqtt_client.publish(
            downlink_topic,
            payload_json,
            qos=1
        )

        assert info.rc == 0, "第一次发布失败"

        logger.info(f"第一次发布成功，MID：{info.mid}")

        # 6. 监听配置
        second_sent = False

        # 第一次等待传输达到50%的时间
        deadline = time.monotonic() + timeout

        # 第二次下发后监听90秒
        post_duplicate_timeout = 90

        while True:

            now = time.monotonic()

            if not second_sent:

                if now >= deadline:
                    logger.warning("等待传输50%超时")
                    break

                remaining = deadline - now

            else:

                if now >= deadline:
                    logger.info("第二次下发后的监听时间结束")
                    break

                remaining = deadline - now

            # 7. 获取 MQTT 消息
            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                continue

            # 8. JSON 解析
            try:

                data = json.loads(message["payload"])

            except json.JSONDecodeError:

                logger.warning(
                    f"非法 JSON：{message['payload']}"
                )

                continue

            # 9. 匹配 taskId
            if not OtaParser.match_task(data, task_id):
                continue

            logger.info(
                f"收到时间：{time.strftime('%H:%M:%S')}"
            )

            logger.info(
                f"OTA 原始响应：{json.dumps(data, ensure_ascii=False)}"
            )

            msg_type = data.get("msgType")

            download = OtaParser.parse_percent(
                data.get("downloadPercent")
            )

            transfer = OtaParser.parse_percent(
                data.get("transferPercent")
            )

            result = data.get("result")

            # 10. 记录下载进度
            if download is not None:
                logger.info(f"当前下载进度：{download}%")

            # 11. 记录传输进度
            if transfer is not None:
                logger.info(f"当前传输进度：{transfer}%")

            # 12. 传输达到50%，第二次下发
            if (
                    not second_sent
                    and transfer == 50
                    and OtaParser.match_device(data, target_mac)
            ):
                logger.info("=" * 50)
                logger.info("蓝牙传输达到50%，准备第二次下发")

                info = mqtt_client.publish(
                    downlink_topic,
                    payload_json,
                    qos=1
                )

                assert info.rc == 0, "第二次发布失败"

                second_sent = True

                # 重新计算监听截止时间
                deadline = (
                        time.monotonic() + post_duplicate_timeout
                )

                logger.info(f"第二次发布成功，MID：{info.mid}")

                logger.info(
                    f"第二次下发时间：{time.strftime('%H:%M:%S')}"
                )

                logger.info(
                    f"第二次下发后继续监听：{post_duplicate_timeout}秒"
                )

            # 13. 收到最终结果，只记录，不退出
            if msg_type == "result":

                logger.info("=" * 50)

                logger.info("收到 OTA 最终响应")

                logger.info(f"result：{result}")

                logger.info(f"下载进度：{data.get('downloadPercent')}")

                logger.info(f"传输进度：{data.get('transferPercent')}")

                if result == "0":
                    logger.warning("收到 OTA 失败响应，继续监听")

                elif result == "1":
                    logger.info("收到 OTA 成功响应，继续监听")

                else:
                    logger.warning(f"未知 result：{result}")

        # 14. 测试结束
        logger.info("=" * 50)

        logger.info(f"是否执行第二次下发：{second_sent}")

        logger.info("OTA 重复 taskId 观察测试结束")


