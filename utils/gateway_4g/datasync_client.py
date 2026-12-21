import json
import queue
import time
from datetime import datetime, timedelta

from utils.gateway_4g.connect_client import ConnectClient
from utils.logger import logger


class DataSyncClient(ConnectClient):
    @classmethod
    def send_command(cls, mqtt_client, gateway, device, timestamps):
        """发指令时将相对时间转换为 Unix 毫秒时间戳。"""
        topic = gateway["downlink_topic"]
        logger.info(f"准备发送 datasync，网关 {gateway['usbmac']}，设备 {device['mac']}，主题 {topic}")
        payload = cls.build_payload(gateway, device, "datasync")
        now_ms = time.time_ns() // 1_000_000
        now = datetime.fromtimestamp(now_ms / 1000)
        start = (now - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0)
        logger.info(
            f"datasync taskId={payload['taskId']}，按测试机本地时间解析毫秒时间戳，"
            f"前天零点 {start}，当前时间 {now.isoformat(timespec='milliseconds')}"
        )
        for key in ("now_timestamp", "start_timestamp", "end_timestamp"):
            value = timestamps.get(key)
            if value == "now":
                value = now_ms
            elif value == "day_before_yesterday":
                value = int(start.timestamp()) * 1000
            if value is not None and value != "":
                payload["data"][key] = value
                logger.info(f"datasync taskId={payload['taskId']}，添加 {key}={value}")

        sent_at = time.monotonic()
        sent = cls.publish_command(mqtt_client, topic, payload)
        assert sent, f"datasync 发布失败，taskId={payload['taskId']}，主题 {topic}"
        logger.info(f"datasync 已提交，taskId={payload['taskId']}，发送时间（单调秒）{sent_at:.6f}")
        return payload, sent_at

    @classmethod
    def disconnect(cls, mqtt_client, responses, gateway, payload):
        """沿用同步任务 ID 和目标设备，断开时不携带同步时间戳。"""
        data = payload["data"].copy()
        task = f"网关 {data['usbmac']}，设备 {data['mac']}，taskId={payload['taskId']}"
        topic = gateway["downlink_topic"]
        logger.info(f"准备下发 bcgstop，{task}，主题 {topic}")
        data["action"] = "bcgstop"
        for key in ("now_timestamp", "start_timestamp", "end_timestamp"):
            data.pop(key, None)
        stop_payload = {**payload, "data": data}
        try:
            sent_at = time.monotonic()
            sent = cls.publish_command(mqtt_client, topic, stop_payload)
            assert sent, f"bcgstop 发布失败，{task}"
            logger.info(f"等待 bcgstop 回执，{task}，主题 {gateway['response_topic']}，超时 15 秒")
            stopped_at = cls.wait_response(responses, stop_payload, timeout=15)
        except Exception:
            logger.exception(f"bcgstop 下发或回执校验失败，{task}")
            raise
        logger.info(f"bcgstop 回执验证通过，{task}，result=1，耗时 {stopped_at - sent_at:.2f} 秒")

    @staticmethod
    def check_sync(messages, payload, sent_at, config):
        """保留早于回执到达的数据，所有同步包共用一个截止时间。"""
        command = payload["data"]
        task_id = payload["taskId"]
        mac = command["mac"].replace(":", "").upper()
        target = f"datasync taskId={task_id}，网关 {command['usbmac']}，设备 {mac}"
        timeout = config["sync_timeout"]
        limit = config["max_records"]
        deadline = time.monotonic() + timeout
        total = 0
        logger.info(f"等待 CONNECT/SYNC/DATA，{target}，超时 {timeout} 秒，每包最多 {limit} 条")
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AssertionError(f"{target}，{timeout} 秒内未收到结束包，已收到 {total} 条")
            try:
                message = messages.get(timeout=min(10, remaining))
            except queue.Empty:
                remaining = max(0, deadline - time.monotonic())
                logger.info(f"等待同步结束，{target}，已有 {total} 条，剩余 {remaining:.1f} 秒")
                continue
            if message["received_at"] < sent_at:
                logger.debug(f"跳过发送前的同步包，{target}")
                continue

            packet = json.loads(message["payload"])
            assert isinstance(packet, dict), f"{target}，同步包应为对象，实际 {type(packet).__name__}"
            # 兼容直接上报和 CONNECT 的 device 数组格式。
            items = packet.get("device", [packet])
            assert isinstance(items, list), f"{target}，device 应为列表，实际 {type(items).__name__}"
            for item in items:
                assert isinstance(item, dict), f"{target}，设备条目应为对象，实际 {type(item).__name__}"
                data = {**packet, **item}
                if isinstance(item.get("data"), dict):
                    data.update(item["data"])
                if data.get("usbmac", command["usbmac"]) != command["usbmac"]:
                    continue
                if data.get("taskId", task_id) != task_id:
                    continue
                if "mac" in data:
                    if str(data["mac"]).replace(":", "").upper() != mac:
                        continue
                elif "taskId" not in data:
                    raise AssertionError(f"{target}，无法识别同步包，实际字段 {list(data)}")

                seq = data.get("pkgSeq")
                result = data.get("syncResult")
                end = data.get("isEnd", False)
                logger.info(f"{target}，pkgSeq={seq}，isEnd={end!r}，syncResult={result!r}，字段 {list(data)}")
                assert result not in ("rtc_error", "sync_error", "ble_interrupt"), (
                    f"{target}，pkgSeq={seq}，同步异常 {result}"
                )
                assert isinstance(end, bool), f"{target}，isEnd 应为布尔值，实际 {end!r}"
                # 结束包可以单独发送，也可以携带最后一批记录。
                records = data.get("syncData")
                count = data.get("syncDataCnt")
                has_records = "syncData" in data or data.get("syncDataCnt", 0) != 0
                if end:
                    logger.info(
                        f"{target}，结束包 {seq}，syncDataCnt={count!r}，"
                        f"syncData 类型={type(records).__name__}，是否为空字典={records == {}}"
                    )
                    if records == {} and type(count) is int and count == 0:
                        has_records = False
                        logger.info(f"{target}，结束包 {seq} 为空字典且声明 0 条，累计 {total} 条")
                if not end or has_records or "connResult" in data:
                    assert str(data.get("connResult")) == "1", (
                        f"{target}，pkgSeq={seq}，预期 connResult=1，实际 {data.get('connResult')!r}"
                    )

                if not end or has_records:
                    assert type(seq) is int and seq >= 0, f"{target}，pkgSeq 应为非负整数，实际 {seq!r}"
                    assert isinstance(records, list), f"{target}，包 {seq}，syncData 应为列表，实际 {type(records).__name__}"
                    logger.info(
                        f"{target}，包 {seq}，预期 connResult=1，实际 {data.get('connResult')}，"
                        f"syncDataCnt={count!r}，实际 {len(records)} 条，上限 {limit}"
                    )
                    assert type(count) is int and count == len(records) <= limit, (
                        f"{target}，包 {seq}，声明 {count!r} 条，实际 {len(records)} 条，上限 {limit}"
                    )
                    total += count

                if end:
                    assert result == "complete", f"{target}，预期 syncResult=complete，实际 {result!r}"
                    assert total > 0, f"{target}，同步结束但未收到睡眠记录"
                    logger.info(f"{target}，isEnd=true，syncResult=complete，校验通过，共 {total} 条")
                    return total
