import json
import queue
import time
import uuid

from utils.logger import logger


class ConnectClient:

    @staticmethod
    def publish_command(mqtt_client, topic, payload):
        """下发 MQTT 指令。设备是否执行成功，需要再看回执。"""
        command = f"主题 {topic}"
        if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            command = f"{payload['data'].get('action')}，taskId={payload.get('taskId')}，主题 {topic}"
        logger.info(f"准备下发 {command}，QoS=1")
        try:
            payload_text = json.dumps(payload, ensure_ascii=False)
            logger.info(f"Payload：{payload_text}")
            info = mqtt_client.publish(topic, payload_text, qos=1)
        except Exception:
            logger.exception(f"MQTT 发布异常，{command}")
            raise

        if info.rc != 0:
            logger.error(f"MQTT 发布失败，{command}，预期 rc=0，实际 rc={info.rc}")
            return False

        logger.info(f"MQTT 客户端已接受发布请求，{command}，rc={info.rc}，MID={info.mid}")

        return True

    @staticmethod
    def build_payload(gateway, device, action):
        """生成新的任务 ID，按网关协议组装指令。"""
        logger.info(f"开始组装 {action} 指令，网关 {gateway['usbmac']}，目标设备 {device['mac']}")
        task_id = str(uuid.uuid4())

        payload = {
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

        logger.info(
            f"{action} 指令组装完成，taskId={task_id}，"
            f"设备类型 {device['dev_type']}，UUID 类型 {device['uuid_type']}"
        )
        return payload

    @staticmethod
    def wait_response(messages, payload, timeout):
        """等待当前指令的成功回执，返回收到回执的时间。失败或超时则报错。"""
        task_id = payload["taskId"]
        expected_action = payload["data"]["action"]
        received_count = 0
        logger.info(f"等待 {expected_action} 回执，taskId={task_id}，超时 {timeout} 秒")

        # 所有消息共用同一个截止时间，收到无关消息时不重新计时。
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break

            try:
                message = messages.get(timeout=min(10, remaining))
            except queue.Empty:
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    logger.info(f"仍在等待 {expected_action}，已收到 {received_count} 条响应，剩余 {remaining:.1f} 秒")
                continue

            received_count += 1
            response_text = message["payload"]
            logger.debug(f"响应主题消息：{response_text[:500]}")

            try:
                response = json.loads(response_text)
            except json.JSONDecodeError as error:
                logger.warning(f"等待 {expected_action}，taskId={task_id}，忽略无效 JSON：{error}")
                continue

            if not isinstance(response, dict):
                logger.warning(f"等待 {expected_action}，taskId={task_id}，预期响应为对象，实际为 {type(response).__name__}")
                continue

            if response.get("taskId") != task_id:
                logger.debug(f"忽略其他任务回执，taskId={response.get('taskId')}")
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
                logger.debug(f"忽略 {action} 回执，当前等待 {expected_action}")
                continue

            logger.info(f"收到 {action} 响应：{response}")
            if str(result) != "1":
                logger.error(f"{action} 回执失败，taskId={task_id}，预期 result=1，实际 result={result!r}")
                raise AssertionError(f"{action} 失败：{response}")

            logger.info(f"{action} 回执校验通过，taskId={task_id}，result={result}，共检查 {received_count} 条响应")
            return message["received_at"]

        reason = (
            f"{expected_action} 响应超时，taskId={task_id}，"
            f"响应主题收到 {received_count} 条消息，无匹配回执"
        )
        logger.error(f"{reason}，等待上限 {timeout} 秒")
        raise AssertionError(reason)

    @staticmethod
    def wait_data(messages, since, timeout, gateway, device):
        """按 MQTT 接收时间筛选指定网关和设备的波形包。"""
        deadline = since + timeout
        target_mac = device["mac"].replace(":", "").upper()
        target = f"网关 {gateway['usbmac']}，设备 {target_mac}"
        logger.info(f"开始筛选 CONNECT/DATA，{target}，接收窗口 {timeout:.2f} 秒")
        checked = 0

        while True:
            remaining = deadline - time.monotonic()
            try:
                # 即使等待回执耗时较长，也检查窗口内已入队的数据。
                message = messages.get(timeout=max(0, min(10, remaining)))
            except queue.Empty:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    logger.info(f"监听窗口结束，{target}，检查 {checked} 条消息，未匹配到目标数据")
                    return None
                logger.info(f"继续监听 CONNECT/DATA，目标 {target_mac}，剩余 {remaining:.1f} 秒")
                continue

            checked += 1
            logger.info(f"CONNECT/DATA 完整原始报文，接收时间（单调秒）{message['received_at']:.6f}：{message['payload']}")
            # 跳过队列中早于本次检查的历史数据。
            if message["received_at"] < since:
                logger.debug("跳过监听窗口之前的 CONNECT/DATA 消息")
                continue

            if message["received_at"] > deadline:
                logger.info(f"第 {checked} 条消息超出接收窗口 {message['received_at'] - deadline:.2f} 秒，{target}，窗口内无匹配数据")
                return None

            try:
                packet = json.loads(message["payload"])
            except json.JSONDecodeError as error:
                raise AssertionError(f"CONNECT/DATA 无效 JSON：{error}") from error

            assert isinstance(packet, dict), f"CONNECT/DATA 预期 JSON 对象，实际 {type(packet).__name__}"
            if packet.get("usbmac") != gateway["usbmac"]:
                logger.debug(f"跳过其他网关：{packet.get('usbmac')}")
                continue
            devices = packet.get("device")
            assert isinstance(devices, list), f"CONNECT/DATA 的 device 预期列表，实际 {type(devices).__name__}"
            for item in devices:
                assert isinstance(item, dict), f"CONNECT/DATA 设备条目预期对象，实际 {type(item).__name__}"
                mac = str(item.get("mac", "")).replace(":", "").upper()
                if mac == target_mac:
                    logger.info(f"第 {checked} 条消息匹配目标，{target}，距窗口起点 {message['received_at'] - since:.2f} 秒")
                    return message["received_at"], item.get("data")
                logger.debug(f"跳过其他设备：{mac}")

    @staticmethod
    def check_waveform(messages, since, connected_at, gateway, device, waveform):
        """连续检查 MQTT 上报间隔和每次上报中的全部波形帧。"""
        reports = waveform["report_count"]
        frames = waveform["frames_per_report"]
        interval = waveform["interval_ms"]
        tolerance = waveform["tolerance_ms"]
        size = waveform["frame_bytes"]
        header = waveform["frame_header"].upper()
        expected_bytes = frames * size
        logger.info(
            f"开始波形校验，网关 {gateway['usbmac']}，设备 {device['mac']}，连续 {reports} 次上报，"
            f"间隔 {interval}±{tolerance} ms，每次 {frames} 帧，每帧 {size} 字节，帧头 {header}"
        )
        assert reports >= 2 and frames > 0 and size > 0, "至少检查两次上报，帧数和帧长须为正数"
        assert 0 <= tolerance < interval, "上报间隔或容差配置无效"

        # 保留启动回执前已到达的数据，首报不参与间隔判定。
        timeout = connected_at - since + gateway["timeout"]
        for number in range(1, reports + 1):
            label = f"第 {number}/{reports} 次上报"
            remaining = max(0, since + timeout - time.monotonic())
            logger.info(f"等待{label}，剩余 {remaining:.2f} 秒")
            packet = ConnectClient.wait_data(messages, since, timeout, gateway, device)
            assert packet is not None, f"设备 {device['mac']} 等待{label}超时，窗口 {timeout:.3f} 秒"
            received_at, raw = packet
            elapsed = round((received_at - since) * 1000, 3)
            if number == 1:
                logger.info(f"首报距启动指令 {elapsed} ms，以首报接收时间为间隔校验起点")
            else:
                timing = f"{label}与上次间隔 {elapsed} ms，预期 {interval}±{tolerance} ms"
                logger.info(timing)
                assert abs(elapsed - interval) <= tolerance, f"上报间隔异常，{timing}"

            assert isinstance(raw, str), f"{label}预期十六进制字符串，实际 {type(raw).__name__}"
            logger.info(f"{label}完整 data：{raw}")
            logger.info(f"{label}预期 {expected_bytes * 2} 个十六进制字符，实际 {len(raw)} 个")
            assert len(raw) == expected_bytes * 2, (
                f"{label}长度异常，预期 {frames} 帧共 {expected_bytes * 2} 个字符，实际 {len(raw)} 个"
            )
            try:
                data = bytes.fromhex(raw)
            except ValueError as error:
                raise AssertionError(f"{label}十六进制解析失败：{error}") from error
            assert len(data) == expected_bytes, f"{label}预期 {expected_bytes} 字节，实际 {len(data)} 字节"

            for index in range(frames):
                offset = index * size
                frame = data[offset:offset + size].hex().upper()
                actual_header = frame[:len(header)]
                logger.info(
                    f"{label}第 {index + 1}/{frames} 帧，预期帧头 {header}，"
                    f"实际 {actual_header}，完整帧：{frame}"
                )
                assert actual_header == header, (
                    f"{label}第 {index + 1} 帧帧头异常，预期 {header}，实际 {actual_header}"
                )
            logger.info(f"{label}结构校验通过，{frames} 帧，共 {len(data)} 字节")
            since = received_at
            timeout = (interval + tolerance) / 1000

        logger.info(
            f"设备 {device['mac']} 波形校验通过，收到 {reports} 次上报，"
            f"共 {reports * frames} 帧，检查 {reports - 1} 次上报间隔"
        )
