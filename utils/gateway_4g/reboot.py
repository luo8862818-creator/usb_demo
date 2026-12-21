import json
import queue
import time

from utils.gateway_4g.parameter_client import ParameterClient
from utils.logger import logger
from utils.mqtt_client import subscribe_and_wait
from utils.mqtt_listener import clear_queue


def wait_broadcast(client, since, deadline, context):
    logger.info(f"{context}，等待 {client.topic}，剩余 {deadline - time.monotonic():.1f} 秒")
    messages = client.queues[client.topic]
    while time.monotonic() < deadline:
        remaining = max(0, deadline - time.monotonic())
        try:
            message = messages.get(timeout=min(5, remaining))
        except queue.Empty:
            logger.info(f"{context}，等待广播剩余 {max(0, deadline - time.monotonic()):.1f} 秒")
            continue
        received = message["received_at"]
        if received < since or received > deadline:
            continue
        try:
            data = json.loads(message["payload"])
        except json.JSONDecodeError:
            logger.warning(f"{context}，忽略非 JSON 广播")
            continue
        if isinstance(data, dict) and data.get("usbmac") == client.mac:
            devices = data.get("device")
            if isinstance(devices, list) and devices:
                logger.info(f"{context}，收到有效广播，设备数 {len(devices)}，单调时间 {received:.3f}")
                return received
    logger.error(f"{context}，等待 {client.topic} 有效广播超时")
    raise AssertionError(f"{context}，未收到有效广播")


def check_reboot(mqtt_client, action, config, gateway):
    context = f"网关 {gateway['gateway']['usbmac']}，REBOOT action={action}"
    logger.info(f"{context}，准备订阅回执和广播")
    subscribed = []
    try:
        control = ParameterClient(mqtt_client, config, gateway)
        queues = control.queues
        timeout = config["timeout"]
        for topic, messages in queues.items():
            logger.info(f"{context}，订阅 {topic}，超时 {timeout} 秒")
            subscribe_and_wait(mqtt_client, topic, timeout=timeout)
            subscribed.append(topic)
            clear_queue(messages)
            logger.info(f"{context}，已订阅并清空历史消息 {topic}")

        delay = config["delay_seconds"][action]
        if action == "reset_all":
            logger.warning(f"{context}，即将下发恢复出厂指令")
        reply = control.request(action, {}, 1)
        acknowledged = time.monotonic()
        context += f"，taskId={reply['taskId']}"
        since = acknowledged + delay
        recovery_timeout = config["recovery_timeout"]
        logger.info(f"{context}，收到 result=1，仅接受 {delay} 秒后的有效广播，"
                    f"恢复超时 {recovery_timeout} 秒")
        received = wait_broadcast(control, since, since + recovery_timeout, context)
        logger.info(f"{context}，回执后 {received - acknowledged:.2f} 秒收到有效广播，检查通过")
    except Exception:
        logger.exception(f"{context}，重启测试失败")
        raise
    finally:
        for topic in subscribed:
            mqtt_client.unsubscribe(topic)
            clear_queue(queues[topic])
            logger.info(f"{context}，已请求取消订阅并清空队列 {topic}")
