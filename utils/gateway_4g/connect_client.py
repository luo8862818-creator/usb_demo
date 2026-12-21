import json
import queue
import time
import uuid

from utils.logger import logger


class ConnectClient:

    @staticmethod
    def publish_command(mqtt_client, topic, payload):
        """下发 MQTT 指令。设备是否执行成功，需要再看回执。"""
        payload_text = json.dumps(payload, ensure_ascii=False)

        logger.info(f"准备下发指令：{topic}")
        logger.info(f"Payload：{payload_text}")

        info = mqtt_client.publish(topic, payload_text, qos=1)

        if info.rc != 0:
            logger.error("MQTT 指令发布失败")
            return False

        logger.info(f"指令发布成功，MID：{info.mid}")

        return True

    @staticmethod
    def build_payload(gateway, device, action):
        """生成新的任务 ID，按网关协议组装指令。"""
        logger.debug(f"device: {device}")
        task_id = str(uuid.uuid4())

        return {
            "taskId": task_id,
            "type": "cmd",
            "data": {
                "action": action,
                "usbmac": gateway["usbmac"],
                "mac": device["mac"],
                "dev_type": device["dev_type"],
                "uuid_type": device["uuid_type"],
                "service_uuid": device["service_uuid"],
                "write_uuid": device["write_uuid"],
                "notify_uuid": device["notify_uuid"]
            }
        }

    @staticmethod
    def wait_response(messages, payload, timeout):
        """等待当前指令的成功回执，返回收到回执的时间。失败或超时则报错。"""
        task_id = payload["taskId"]
        expected_action = payload["data"]["action"]
        received_count = 0

        # 所有消息共用同一个截止时间，收到无关消息时不重新计时。
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            try:
                message = messages.get(timeout=remaining)
            except queue.Empty:
                break

            received_count += 1
            response_text = message["payload"]
            logger.debug(f"响应主题消息：{response_text[:500]}")

            try:
                response = json.loads(response_text)
            except json.JSONDecodeError:
                logger.warning("忽略非 JSON 响应")
                continue

            if not isinstance(response, dict):
                continue

            if response.get("taskId") != task_id:
                continue

            # 有些回执把 action 和 result 放在 data 里，有些直接放在外层。
            action = response.get("action")
            result = response.get("result")
            data = response.get("data")
            if isinstance(data, dict) and "action" in data:
                action = data["action"]
                result = data.get("result", result)

            # 启停指令共用 taskId，还要核对 action。
            if action != expected_action:
                continue

            logger.info(f"收到 {action} 响应：{response}")
            if str(result) != "1":
                raise AssertionError(f"{action} 失败：{response}")

            return message["received_at"]

        raise AssertionError(
            f"{expected_action} 响应超时，taskId={task_id}，"
            f"响应主题收到 {received_count} 条消息，无匹配回执"
        )

    @staticmethod
    def wait_data(messages, since, timeout):
        """从指定时间开始，取第一包非空数据。超时返回 None。"""
        deadline = time.monotonic() + timeout

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None

            try:
                message = messages.get(timeout=remaining)
            except queue.Empty:
                return None

            # 跳过队列中早于本次检查的历史数据。
            if message["received_at"] < since:
                continue

            payload = message["payload"]
            if payload:
                return payload
