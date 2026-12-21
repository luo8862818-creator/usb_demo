import json
import queue

import time
import uuid
from datetime import datetime

import pytest

from config_loader import load_yaml
from utils.device import filter_devices
from utils.logger import logger
from utils.mqtt_client import subscribe_and_wait, get_topic_queue, publish_message
from utils.mqtt_listener import wait_message, clear_queue
from utils.statistics import get_statistics, calculate_intervals, find_abnormal_intervals

SCENARIOS = load_yaml("gateway_4g_wifi/devices.yaml")["mqtt_scenarios"]

GATEWAYS = load_yaml("gateway_4g_wifi/devices.yaml")["gateways"]


ACTIONS = [
    "reboot",
    "reset_wifi",
    "reset_all"
]

class TestMqtt:

    @pytest.fixture(autouse=True)
    def setup(self, mqtt_client):
        self.client = mqtt_client

    def test_connect(self):
        assert self.client.is_connected()

    def test_subscribe(self, mqtt_topic):
        logger.info(f"测试主题：{mqtt_topic}")

        assert mqtt_topic is not None

    def test_receive(self):
        assert self.client.is_connected()

    def test_mqtt_port(self, mqtt_port):
        logger.info(f"当前测试端口：{mqtt_port}")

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

            logger.info(f"开始监听：{topic}")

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
                        logger.info(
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

            logger.info("两个目标设备均已收到广播")

        finally:
            # 8. 恢复原来的回调
            mqtt_client.on_message = old_callback

            # 取消本次订阅
            mqtt_client.unsubscribe(topic)


class TestMqttQueue:

    def test_receive_message(self, mqtt_client, mqtt_messages):

        topic = "VS/UPLINK/GE/BROADCAST/4851FFFFFF01"

        # 1. 订阅主题
        result, mid = mqtt_client.subscribe(topic)

        assert result == 0, "MQTT 订阅失败"

        logger.info(f"开始监听：{topic}")

        # 2. 等待 MQTT 消息
        try:

            message = mqtt_messages.get(timeout=30)

        except queue.Empty:

            assert False, "30秒内没有收到 MQTT 消息"

        # 3. 打印收到的消息
        logger.info(f"收到 Topic：{message['topic']}")

        # 仅记录解码后的长度，避免将敏感配置写入日志文件。
        logger.info(f"Payload 长度：{len(message['payload'])} 个字符")

        # 4. 解析 JSON
        data = json.loads(message["payload"])

        # 5. 断言
        assert "device" in data

        assert isinstance(data["device"], list)

        logger.info("MQTT 消息接收成功")

    def test_receive_target_devices(self, mqtt_client, mqtt_messages):

        # 1. MQTT 主题
        topic = "VS/UPLINK/GE/BROADCAST/4851FFFFFF01"

        # 2. 目标设备
        target_macs = [
            "4852FF000012",
            "C4D106FFFF15"
        ]

        broadcast_messages = get_topic_queue(
            mqtt_client,
            topic
        )

        # 3. 清理历史消息
        clear_queue(broadcast_messages)

        # 4. 订阅主题
        result = subscribe_and_wait(
            mqtt_client,
            topic,
            timeout=10
        )

        assert result is True
        logger.info(f"开始监听：{topic}")

        # 5. 记录已经收到的设备
        received_macs = set()

        # 6. 设置 30 秒超时时间
        deadline = time.monotonic() + 30

        # 7. 持续接收消息
        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                broadcast_messages,
                timeout=remaining
            )

            # 等待超时
            if message is None:
                break

            # 8. 过滤目标设备
            devices = filter_devices(
                message["payload"],
                target_macs
            )

            # 9. 保存收到的 MAC
            for device in devices:
                mac = device["mac"].replace(":", "").upper()

                received_macs.add(mac)

                logger.info(f"收到目标设备：{mac}")

            # 10. 判断目标设备是否全部收到
            if set(target_macs).issubset(received_macs):
                logger.info("所有目标设备均已收到广播")

                break

        # 11. 最终断言
        for mac in target_macs:
            assert mac in received_macs, (
                f"未收到目标设备广播：{mac}"
            )


class TestMqttMultiTopic:

    def test_receive_multiple_topics(self, mqtt_client):

        # 1. 定义需要监听的 Topic
        topics = [
            "VS/UPLINK/GE/BROADCAST/4851FFFFFF01",
            "VS/UPLINK/GE/CONFIG/RSP/4851FFFFFF01",
            "VS/UPLINK/GE/OTA/RSP/4851FFFFFF01"
        ]

        # 2. 创建每个 Topic 对应的消息队列
        topic_queues = {}

        for topic in topics:
            messages = get_topic_queue(
                mqtt_client,
                topic
            )

            # 清理历史消息
            clear_queue(messages)

            topic_queues[topic] = messages

        # 3. 分别订阅三个主题
        for topic in topics:
            subscribe_and_wait(
                mqtt_client,
                topic,
                timeout=10
            )

        logger.info("开始监听三个 MQTT 主题，监听 30 秒...")

        # 4. 设置监听时间
        deadline = time.monotonic() + 30

        # 5. 记录每个 Topic 收到的消息数量
        message_counts = {
            topic: 0
            for topic in topics
        }

        # 6. 持续监听
        while time.monotonic() < deadline:

            for topic, messages in topic_queues.items():

                while True:

                    try:

                        message = messages.get_nowait()

                    except queue.Empty:

                        break

                    message_counts[topic] += 1

                    logger.info("=" * 60)

                    logger.info(f"收到 Topic：{topic}")

                    # 仅记录解码后的长度，避免将敏感配置写入日志文件。
                    logger.info(f"Payload 长度：{len(message['payload'])} 个字符")

                    logger.info(f"接收时间：{message['received_at']}")

            time.sleep(0.05)

        # 7. 输出统计结果
        logger.info("========== 监听统计 ==========")

        for topic, count in message_counts.items():
            logger.info(f"{topic}")

            logger.info(f"收到消息数量：{count}")

            logger.info("-" * 50)


class TestMqttWildcard:

    def test_receive_all_topics(self, mqtt_client):

        topic = "VS/UPLINK/GE/#"

        # 1. 创建通配符队列
        messages = get_topic_queue(
            mqtt_client,
            topic
        )

        # 2. 清理历史消息
        clear_queue(messages)

        # 3. 订阅
        result = subscribe_and_wait(
            mqtt_client,
            topic,
            timeout=10
        )

        assert result is True

        logger.info(f"开始监听：{topic}")

        # 4. 监听30秒
        deadline = time.monotonic() + 30

        received_count = 0

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                break

            received_count += 1

            logger.info("=" * 60)

            logger.info(f"实际 Topic：{message['topic']}")

            # 仅记录解码后的长度，避免将敏感配置写入日志文件。
            logger.info(f"Payload 长度：{len(message['payload'])} 个字符")

        logger.info(f"总共收到：{received_count} 条消息")


class TestMqttMultiDevice:
    DEVICE_CONFIG = load_yaml("gateway_4g_wifi/devices.yaml")

    TARGET_MACS = DEVICE_CONFIG["broadcast"]["target_macs"]

    def test_receive_multiple_devices(self, mqtt_client):

        config = load_yaml("gateway_4g_wifi/devices.yaml")

        logger.info(f'config = {config}')
        broadcast_config = config["broadcast"]
        topic = broadcast_config["topic"]
        target_macs = broadcast_config["target_macs"]
        timeout = broadcast_config["timeout"]

        logger.info(f"开始监听：{topic}")

        messages = get_topic_queue(
            mqtt_client,
            topic
        )

        clear_queue(messages)

        subscribe_and_wait(
            mqtt_client,
            topic,
            timeout=10
        )

        device_stats = {
            mac: {
                "count": 0,
                "received": False
            }
            for mac in target_macs
        }

        deadline = time.monotonic() + timeout

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            logger.debug(f'获取的数据是 {message}')
            if message is None:
                break

            devices = filter_devices(
                message["payload"],
                target_macs
            )

            for device in devices:
                mac = device["mac"].replace(":", "").upper()

                device_stats[mac]["count"] += 1

                device_stats[mac]["received"] = True

                logger.info(f'设备：{mac},  f"广播次数：{device_stats[mac]['count']}')

            # 所有设备都收到广播后提前结束
            if all(
                    item["received"]
                    for item in device_stats.values()
            ):
                break

        logger.info("========== 设备广播统计 ==========")

        for mac, stats in device_stats.items():
            logger.info(f'MAC：{mac}, 广播次数: {stats['count']}, 是否收到：{stats['received']}')

            assert stats["received"], f"设备未收到广播：{mac}"

    @pytest.mark.parametrize(
        "mac",
        TARGET_MACS,
        ids=TARGET_MACS
    )
    def test_mac_config(self,mac):

        logger.info(f"当前测试设备：{mac}")

        assert len(mac) == 12


class TestMqttScenarios:

    @pytest.mark.parametrize(
        "case",
        SCENARIOS,
        ids=[case["id"] for case in SCENARIOS]
    )
    def test_subscribe_scenarios(self, mqtt_client, case):

        # 1. 获取当前场景配置
        topic = case["topic"]

        timeout = case["timeout"]

        logger.info(f"当前测试场景：{case['id']}")

        # 2. 获取对应消息队列
        messages = get_topic_queue(
            mqtt_client,
            topic
        )

        # 3. 清理历史消息
        clear_queue(messages)

        # 4. 订阅并等待 Broker 确认
        result = subscribe_and_wait(
            mqtt_client,
            topic,
            timeout=timeout
        )

        # 5. 断言
        assert result is True

        logger.info(f"订阅验证完成：{topic}")

# 重置网关
class TestGatewayCommand:

    CONFIG = load_yaml("gateway_4g_wifi/devices.yaml")["reboot"]

    @pytest.mark.parametrize(
        "action",
        CONFIG["actions"],
        ids=CONFIG["actions"]
    )
    def test_gateway_command(self, mqtt_client, action):

        # 1. 获取配置
        usbmac = self.CONFIG["usbmac"]

        downlink_topic = self.CONFIG["downlink_topic"]

        response_topic = self.CONFIG["response_topic"]

        timeout = self.CONFIG["timeout"]

        # 2. 生成唯一 taskId
        task_id = str(uuid.uuid4())

        logger.info("=" * 50)

        logger.info(f"开始测试指令：{action}")

        logger.info(f"网关 MAC：{usbmac}")

        logger.info(f"taskId：{task_id}")

        # 3. 获取响应消息队列
        messages = get_topic_queue(
            mqtt_client,
            response_topic
        )

        # 4. 清理历史消息
        clear_queue(messages)

        # 5. 先订阅响应主题
        subscribe_and_wait(
            mqtt_client,
            response_topic,
            timeout=10
        )

        # 6. 组装下发指令
        payload = {
            "taskId": task_id,
            "usbmac": usbmac,
            "action": action
        }

        # 7. 下发指令
        publish_message(
            mqtt_client,
            downlink_topic,
            payload
        )

        # 8. 等待网关响应
        deadline = time.monotonic() + timeout

        response = None

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                break

            # 9. 解析响应 JSON
            data = json.loads(message["payload"])

            logger.debug(f"收到网关响应：{data}")

            # 10. 匹配 taskId
            if data.get("taskId") != task_id:

                logger.warning(
                    f"忽略其他任务响应：{data.get('taskId')}"
                )

                continue

            response = data

            break

        # 11. 判断是否收到响应
        assert response is not None, (
            f"网关没有返回指令响应：{action}"
        )

        # 12. 校验响应内容
        assert response["usbmac"].upper() == usbmac.upper()

        assert response["action"] == action

        assert "result" in response

        logger.info(f"指令响应成功匹配：{action}")

        logger.info(f"网关返回 result：{response['result']}")


class TestGatewayConfig:

    @pytest.mark.parametrize(
        "gateway",
        GATEWAYS,
        ids=[gateway["id"] for gateway in GATEWAYS]
    )
    def test_gateway_config(self, gateway):

        logger.info(f"当前测试网关：{gateway['id']}")

        logger.info(f"网关 MAC：{gateway['usbmac']}")

        assert len(gateway["usbmac"]) == 12



class TestGatewayCombination:

    @pytest.mark.parametrize(
        "gateway",
        GATEWAYS,
        ids=[gateway["id"] for gateway in GATEWAYS]
    )
    @pytest.mark.parametrize(
        "action",
        ACTIONS,
        ids=ACTIONS
    )
    def test_gateway_action(self, gateway, action):

        logger.info("=" * 50)

        logger.info(f"当前网关：{gateway['id']}")

        logger.info(f"网关 MAC：{gateway['usbmac']}")

        logger.info(f"当前指令：{action}")

        assert len(gateway["usbmac"]) == 12

        assert action in ACTIONS



class TestGatewayCommandData:

    @pytest.mark.parametrize(
        "gateway",
        GATEWAYS,
        ids=[gateway["id"] for gateway in GATEWAYS]
    )
    @pytest.mark.parametrize(
        "action",
        ["reboot", "reset_wifi", "reset_all"],
        ids=["reboot", "reset_wifi", "reset_all"]
    )
    def test_gateway_command(
        self,
        mqtt_client,
        gateway,
        action
    ):

        # 1. 获取网关配置
        usbmac = gateway["usbmac"]

        downlink_topic = gateway["downlink_topic"]

        response_topic = gateway["response_topic"]

        timeout = gateway["timeout"]

        # 2. 生成 taskId
        task_id = str(uuid.uuid4())

        logger.info("=" * 50)

        logger.info(f"当前网关：{gateway['id']}")

        logger.info(f"网关 MAC：{usbmac}")

        logger.info(f"当前指令：{action}")

        logger.info(f"taskId：{task_id}")

        # 3. 获取响应队列
        messages = get_topic_queue(
            mqtt_client,
            response_topic
        )

        # 4. 清理历史消息
        clear_queue(messages)

        # 5. 订阅响应 Topic
        subscribe_and_wait(
            mqtt_client,
            response_topic,
            timeout=10
        )

        # 6. 组装指令
        payload = {
            "taskId": task_id,
            "usbmac": usbmac,
            "action": action
        }

        # 7. 下发指令
        publish_message(
            mqtt_client,
            downlink_topic,
            payload
        )

        # 8. 等待响应
        deadline = time.monotonic() + timeout

        response = None

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                break

            data = json.loads(message["payload"])

            logger.debug(f"收到网关响应：{data}")

            if data.get("taskId") != task_id:

                logger.warning(
                    f"忽略其他任务响应：{data.get('taskId')}"
                )

                continue

            response = data

            break

        # 9. 校验响应
        assert response is not None, (
            f"网关没有返回指令响应：{action}"
        )

        required_fields = [
            "taskId",
            "usbmac",
            "action",
            "result"
        ]

        for field in required_fields:

            assert field in response, (
                f"响应缺少字段：{field}"
            )

        assert response["taskId"] == task_id

        assert response["usbmac"].upper() == usbmac.upper()

        assert response["action"] == action

        assert response["result"] == 1, (
            f"指令执行失败：{action}"
        )

        logger.info(f"指令执行成功：{action}")



class TestBroadcastStatistics:

    def test_broadcast_interval(self, mqtt_client):

        topic = "VS/UPLINK/GE/BROADCAST/4851FFFFFF01"

        target_mac = "4852FF000012"

        # 1. 获取消息队列
        messages = get_topic_queue(
            mqtt_client,
            topic
        )

        # 2. 清理历史消息
        clear_queue(messages)

        # 3. 订阅
        subscribe_and_wait(
            mqtt_client,
            topic,
            timeout=10
        )

        logger.info(f"开始监听设备：{target_mac}")

        # 4. 保存接收时间
        timestamps = []

        # 5. 监听30秒
        deadline = time.monotonic() + 30

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            logger.debug(f'这个时间怎么变化的：{remaining}')

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                break

            devices = filter_devices(
                message["payload"],
                [target_mac]
            )

            for device in devices:

                timestamps.append(
                    message["received_at"]
                )

                logger.info(
                    f"收到广播：{device['mac']}"
                )

        # 6. 计算间隔
        intervals = calculate_intervals(timestamps)

        assert len(timestamps) >= 2, "收到的广播不足两次"

        # 7. 统计
        result = get_statistics(intervals)

        logger.info(f"广播次数：{len(timestamps)}")

        logger.info(f"平均间隔：{result['average']:.3f} 秒")

        logger.info(f"最小间隔：{result['min']:.3f} 秒")

        logger.info(f"最大间隔：{result['max']:.3f} 秒")

class TestBroadcastStability:

    CONFIG = load_yaml("gateway_4g_wifi/devices.yaml")["broadcast_stability"]

    def test_broadcast_stability(self, mqtt_client):

        # 1. 获取配置
        topic = self.CONFIG["topic"]
        target_mac = self.CONFIG["target_mac"]
        duration = self.CONFIG["duration"]
        max_interval = self.CONFIG["max_interval"]

        logger.info("=" * 50)
        logger.info("开始广播稳定性测试")
        logger.info(f"目标设备：{target_mac}")
        logger.info(f"监听时长：{duration} 秒")
        logger.info(f"最大允许间隔：{max_interval} 秒")

        # 2. 获取消息队列
        messages = get_topic_queue(
            mqtt_client,
            topic
        )

        # 3. 清理历史消息
        clear_queue(messages)

        # 4. 订阅广播主题
        subscribe_and_wait(
            mqtt_client,
            topic,
            timeout=10
        )

        # 5. 记录广播接收时间
        timestamps = []

        # 6. 开始监听
        deadline = time.monotonic() + duration

        while time.monotonic() < deadline:

            remaining = deadline - time.monotonic()

            message = wait_message(
                messages,
                timeout=remaining
            )

            if message is None:
                break

            # 7. 过滤目标设备
            devices = filter_devices(
                message["payload"],
                [target_mac]
            )

            for device in devices:

                timestamps.append(
                    message["received_at"]
                )

                logger.info(
                    f"收到广播：{device['mac']}"
                )

        # 8. 检查广播数量
        assert len(timestamps) >= 2, (
            f"广播数量不足，实际收到：{len(timestamps)} 次"
        )

        # 9. 计算广播间隔
        intervals = calculate_intervals(timestamps)

        # 10. 统计数据
        result = get_statistics(intervals)

        logger.info("=" * 50)
        logger.info(f"广播次数：{len(timestamps)}")
        logger.info(f"间隔数量：{len(intervals)}")
        logger.info(f"平均间隔：{result['average']:.3f} 秒")
        logger.info(f"最小间隔：{result['min']:.3f} 秒")
        logger.info(f"最大间隔：{result['max']:.3f} 秒")

        # 11. 检查异常间隔
        abnormal = find_abnormal_intervals(
            intervals,
            max_interval
        )

        logger.info(f"异常间隔数量：{len(abnormal)}")

        for item in abnormal:

            logger.error(
                f"第 {item['index']} 个间隔异常："
                f"{item['interval']:.3f} 秒"
            )

        # 12. 最终断言
        assert not abnormal, (
            f"广播稳定性测试失败，"
            f"发现 {len(abnormal)} 次异常间隔"
        )

        logger.info("广播稳定性测试通过")
