import json
import queue
import re
import time
import uuid

from utils.gateway_4g.broadcast_stats import collect_packets
from utils.gateway_4g.connect_client import ConnectClient
from utils.logger import logger
from utils.mqtt_client import get_topic_queue


class ParameterClient:
    def __init__(self, mqtt_client, config, broadcast):
        self.mac = broadcast["gateway"]["usbmac"]
        logger.info(f"初始化网关 {self.mac} 参数测试队列")
        self.client = mqtt_client
        self.config = config
        self.broadcast = broadcast["broadcast"]
        self.downlink = config["downlink"].format(usbmac=self.mac)
        self.response = config["response"].format(usbmac=self.mac)
        self.topic = broadcast["gateway"]["broadcast_topic"]
        self.queues = {
            self.response: get_topic_queue(mqtt_client, self.response),
            self.topic: get_topic_queue(mqtt_client, self.topic),
        }
        logger.info(f"参数下行 {self.downlink}，回执 {self.response}，广播 {self.topic}")

    def request(self, action, changes, expected_result):
        task = str(uuid.uuid4())
        context = f"网关 {self.mac}，{action}，taskId={task}"
        logger.info(f"{context}，下发 {self.downlink}，字段 {list(changes)}")
        payload = {"taskId": task, "usbmac": self.mac, "action": action, **changes}
        if not ConnectClient.publish_command(self.client, self.downlink, payload):
            raise AssertionError(f"{context} 发布失败")

        timeout = self.config["timeout"]
        logger.info(f"{context}，等待 {self.response}，超时 {timeout} 秒")
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            remaining = max(0, deadline - time.monotonic())
            try:
                message = self.queues[self.response].get(timeout=min(5, remaining))
            except queue.Empty:
                logger.info(f"{context}，等待回执剩余 {max(0, deadline - time.monotonic()):.1f} 秒")
                continue
            try:
                reply = json.loads(message["payload"])
            except json.JSONDecodeError:
                logger.warning(f"{context}，忽略非 JSON 回执")
                continue
            if not isinstance(reply, dict):
                continue
            if isinstance(reply.get("data"), dict):
                reply.update(reply["data"])
            if reply.get("taskId") != task:
                continue
            logger.info(f"{context}，收到 {self.response} 原始回执：{message['payload']}")
            assert reply.get("usbmac") == self.mac, f"{context} 回执网关不匹配：{reply.get('usbmac')}"
            assert reply.get("action", action) == action, f"{context} 回执指令错误：{reply.get('action')}"
            result = reply.get("result")
            logger.info(f"{context}，预期 result={expected_result}，实际 {result}")
            assert result == expected_result, f"{context} 预期 result={expected_result}，实际 {result}"
            failed = reply.get("failed")
            if expected_result == 0:
                field = next(iter(changes))
                assert failed == field or (
                    isinstance(failed, (list, dict)) and field in failed
                ), f"{context} failed 未包含 {field}"
            else:
                assert not failed, f"{context} 成功回执含失败项"
            logger.info(f"{context}，回执校验完成，failed 非空={bool(failed)}")
            return reply

        logger.error(f"{context}，等待 {self.response} 超过 {timeout} 秒")
        raise AssertionError(f"{context} 回执超时")

    def get(self):
        logger.info(f"网关 {self.mac} 获取当前参数，预期型号 {self.config['model']}")
        try:
            reply = self.request("get", {}, 1)
            model = reply.get("model")
            assert model == self.config["model"], f"型号错误，实际 {model}"
            assert reply.get("version"), "缺少固件版本"
            if isinstance(reply.get("config"), dict):
                reply.update(reply["config"])
            missing = []
            for field in [*self.config["values"], "mqtt_server"]:
                if reply.get(field) is None:
                    missing.append(field)
            assert not missing, f"配置字段缺失：{missing}"
            logger.info(f"网关 {self.mac} 型号 {model}，版本 {reply['version']}，配置字段齐全")
            return reply
        except Exception:
            logger.exception(f"网关 {self.mac} 获取或校验配置失败")
            raise

    def same_value(self, field, expected, actual):
        logger.info(f"网关 {self.mac} 核对 {field}，预期 {expected!r}，实际 {actual!r}")
        if field == "auto_reset_time":
            # 仅对合法小时忽略前导零，避免把其他异常值转换成有效小时。
            hour = r"(?:[01]?[0-9]|2[0-3])"
            if re.fullmatch(hour, str(expected)) and re.fullmatch(hour, str(actual)):
                expected = int(expected)
                actual = int(actual)
        elif field == "net_log_level":
            codes = self.config["log_level_codes"]
            if isinstance(expected, str):
                expected = codes.get(expected, expected)
            if isinstance(actual, str):
                actual = codes.get(actual, actual)
        matched = expected == actual
        logger.info(f"网关 {self.mac} {field} 比较结果：{expected!r} 与 {actual!r} 一致={matched}")
        return matched

    def set_and_check(self, field, value, original, invalid=False):
        logger.info(f"网关 {self.mac} 设置 {field}={value}，预期拒绝={invalid}")
        try:
            assert field in self.config["values"] and field != "mqtt_server", "不支持写入该字段"
            expected = original.copy()
            if not invalid:
                expected[field] = value
            self.request("set", {field: value}, 0 if invalid else 1)
            logger.info(f"网关 {self.mac} 设置回执符合预期，立即发送 get 核对 {field}={expected[field]}")
            current = self.get()
            differences = []
            for key in self.config["values"]:
                if not self.same_value(key, expected[key], current[key]):
                    differences.append(f"{key} 预期 {expected[key]!r}，实际 {current[key]!r}")
            if current["mqtt_server"] != original["mqtt_server"]:
                differences.append("mqtt_server 与原配置不一致")
            assert not differences, f"网关 {self.mac} 设置 {field} 后回读失败：{'；'.join(differences)}"
            logger.info(f"网关 {self.mac} 回读 {field}={current[field]} 符合预期，按回读配置校验广播")
            self.check_broadcast(current, field)
            logger.info(f"网关 {self.mac} 设置 {field}={value} 后回读及广播验证通过")
        except Exception:
            logger.exception(f"网关 {self.mac} 设置或验证 {field}={value} 失败")
            raise

    def check_broadcast(self, expected, field):
        period = float(expected["scan_report_time"])
        threshold = -int(expected["filter_rssi"])
        masks = expected["sm02_filter_mask"] + expected["sc02_filter_mask"]
        logger.info(f"网关 {self.mac} 校验广播，周期 {period}s，RSSI ≥ {threshold}，前缀 {masks}")
        assert period > 0 and -100 <= threshold <= -1, "广播周期或 RSSI 配置越界"
        prefixes = []
        for mask in masks:
            prefix = mask.replace(":", "").replace("-", "").upper()
            assert re.fullmatch("[0-9A-F]{1,12}", prefix), f"无效前缀 {mask}"
            prefixes.append(prefix)

        duration = period * self.config["listen_cycles"]
        minimum = max(1, self.config["min_packets"])
        if field == "scan_report_time":
            minimum = max(2, minimum)
        logger.info(f"核对 {field}，等待 {self.topic} 新广播 {duration}s，至少 {minimum} 包")
        start = time.monotonic()
        end = start + duration
        packets = collect_packets(self.queues[self.topic], start, end)
        assert len(packets) >= minimum, (
            f"网关 {self.mac} {field} 回读已通过，广播不足：{duration}s 收到 {len(packets)} 包，"
            f"至少需要 {minimum} 包"
        )

        # 功能测试确认能观察到目标周期，持续稳定性由独立广播用例判定。
        if field == "scan_report_time":
            timing = self.broadcast["timing"]
            scale = period / timing["target_interval"]
            lower = timing["min_interval"] * scale
            upper = timing["max_interval"] * scale
            intervals = []
            for index in range(1, len(packets)):
                gap = packets[index]["received_at"] - packets[index - 1]["received_at"]
                intervals.append(round(gap, 9))
            logger.info(f"网关 {self.mac} 目标周期 {period}s，允许 {lower}~{upper}s，实际间隔 {intervals}")
            assert any(lower <= gap <= upper for gap in intervals), (
                f"广播周期回读为 {period}s，但没有相邻包间隔在 {lower}~{upper}s 内，实际 {intervals}"
            )

        limit = self.broadcast["device_limit"]
        for number, packet in enumerate(packets, 1):
            data = json.loads(packet["payload"])
            label = f"网关 {self.mac} 第 {number} 包"
            assert isinstance(data, dict), f"{label} 广播格式错误"
            assert data.get("usbmac") == self.mac, f"{label} 实际网关 {data.get('usbmac')}"
            devices = data.get("device")
            assert isinstance(devices, list), f"{label} device 应为列表"
            logger.info(f"{label} 预期 1~{limit} 台，实际 {len(devices)} 台")
            assert 1 <= len(devices) <= limit, f"{label} 设备数量异常：{len(devices)}"
            for device in devices:
                assert isinstance(device, dict), f"{label} 设备格式错误"
                mac = str(device.get("mac")).replace(":", "").replace("-", "").upper()
                rssi = str(device.get("rssi"))
                logger.debug(f"{label} 设备 {mac}，RSSI={rssi}")
                assert re.fullmatch("[0-9A-F]{12}", mac), f"{label} MAC 格式错误：{mac}"
                assert mac.startswith(tuple(prefixes)), f"{label} {mac} 不符合白名单 {prefixes}"
                assert re.fullmatch("-?[0-9]+", rssi), f"{label} {mac} RSSI 格式错误：{rssi}"
                assert threshold <= int(rssi) <= 0, f"{label} {mac} RSSI={rssi} 超出 [{threshold}, 0]"
        logger.info(f"网关 {self.mac} {field} 广播检查通过，共 {len(packets)} 包，"
                    f"已核对设备数量、白名单和 RSSI，检查周期={field == 'scan_report_time'}")
