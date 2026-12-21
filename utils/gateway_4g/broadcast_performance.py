import json
import math
import queue
import random
import time
from collections import Counter, deque

from utils.logger import logger
from utils.mqtt_client import get_topic_queue, publish_message, subscribe_and_wait


def build_devices(config):
    count = config["device_count"]
    samples = config["samples"]
    interval = config["extra_prefix_interval"]
    prefixes = config["extra_prefixes"]
    logger.info(f"按 {len(samples)} 种广播样本生成 {count} 台模拟设备，"
                f"额外前缀 {prefixes}，插入间隔 {interval} 台")
    if not samples or not 1 <= count <= 65535:
        raise ValueError(f"需要广播样本且设备数应在 1~65535，实际 {count} 台")
    if type(interval) is not int or interval < 0 or (interval and not prefixes):
        raise ValueError(f"额外前缀间隔应为非负整数，启用时前缀不能为空，实际 {interval}、{prefixes}")
    devices = []
    counts = Counter()
    extra_count = 0
    for index in range(count):
        sample = samples[index % len(samples)]
        prefix = sample["prefix"]
        if interval and (index + 1) % interval == 0:
            prefix = prefixes[extra_count % len(prefixes)]
            extra_count += 1
        counts[prefix] += 1
        suffix = (index + 1).to_bytes(2, "big").hex(":")
        mac = f"{prefix}:fe:ed:{suffix}"
        devices.append({"mac": mac, "rssi": "", "adv": sample["adv"]})
    logger.info(f"额外前缀设备 {extra_count} 台，各前缀设备数 {dict(counts)}")
    logger.info(f"已生成 {count} 台设备，首台 {devices[0]['mac']}，末台 {devices[-1]['mac']}")
    return devices


def run_broadcast_load(client, gateway, config):
    topic = gateway["broadcast_topic"]
    mac = gateway["usbmac"]
    hz = config["frequency_hz"]
    duration = config["duration_seconds"]
    batch = config["batch_size"]
    interval = config["report_seconds"]
    drain = config["drain_seconds"]
    timeout = config["subscribe_timeout"]
    logger.info(f"网关 {mac} 广播压测 {topic}，每包最多 {batch} 台，{hz} Hz，持续 {duration}s")
    for key in ("frequency_hz", "duration_seconds", "batch_size", "report_seconds",
                "drain_seconds", "subscribe_timeout"):
        if type(config[key]) is not int or config[key] <= 0:
            raise ValueError(f"{key} 必须是正整数，实际 {config[key]}")
    if batch > 20 or config["rssi_min"] > config["rssi_max"]:
        raise ValueError(f"每包最多20台且 RSSI 上下限须有序，当前每包 {batch} 台")
    if not topic.endswith("/" + mac):
        raise ValueError(f"网关 {mac} 与广播主题 {topic} 不匹配")

    devices = build_devices(config)
    total = len(devices) * hz * duration
    messages = get_topic_queue(client, topic)
    # 公共 publish_message 使用 json.dumps(..., ensure_ascii=False)。
    # 按相同序列化结果逐字匹配，排除真实网关广播。相同内容按发送先后匹配。
    pending = {}
    covered = set()
    received_by_prefix = Counter()
    delays = []
    sent = failed = received = duplicates = unrelated = repeated = 0
    packet = 0
    logger.info(f"等待 {topic} 订阅确认，超时 {timeout}s，计划发送 {total} 条记录")
    try:
        subscribe_and_wait(client, topic, timeout=timeout)
        logger.info(f"订阅 {topic} 成功，开始按每秒 {len(devices) * hz} 条发送")
        start = time.monotonic()
        end = start + duration
        next_report = start + interval
        round_index = 0
        backlog = 0
        draining = False
        while True:
            now = time.monotonic()
            if now >= next_report:
                logger.info(f"网关 {mac} 已用 {now-start:.1f}s，尝试 {packet} 包，发送 {sent} 条，"
                            f"失败 {failed}，回收 {received}，待回收 {sent-received}，"
                            f"重复 {duplicates}，覆盖 {len(covered)}/{len(devices)} 台")
                next_report = now + interval

            if now >= end:
                if not draining:
                    draining = True
                    elapsed = now - start
                    deadline = now + drain
                    logger.info(f"网关 {mac} 发送结束，等待 {sent-received} 条回包，超时 {drain}s")
                if now >= deadline:
                    break
                wake = deadline
            else:
                # 使用绝对时间调度，跳过已错过的整轮，避免积压后集中补发。
                wake = start + round_index / hz
                if now >= wake and backlog == 0:
                    round_index = max(round_index, int((now - start) * hz)) + 1
                    for offset in range(0, len(devices), batch):
                        if time.monotonic() >= end:
                            break
                        group = devices[offset:offset + batch]
                        for device in group:
                            device["rssi"] = str(random.randint(config["rssi_min"], config["rssi_max"]))
                        payload = {"usbmac": mac, "device": group}
                        raw = json.dumps(payload, ensure_ascii=False)
                        packet += 1
                        sent_at = time.monotonic()
                        try:
                            publish_message(client, topic, payload)
                        except (RuntimeError, TimeoutError, ValueError):
                            failed += len(group)
                            logger.exception(f"网关 {mac} 第 {packet} 包发送失败，首台 {group[0]['mac']}")
                            if not client.is_connected():
                                raise
                            continue
                        if raw in pending:
                            repeated += 1
                        else:
                            pending[raw] = deque()
                        pending[raw].append(sent_at)
                        sent += len(group)
                        logger.debug(f"网关 {mac} 第 {packet} 包已发送 {len(group)} 条")
                    # 即使本轮发送超时，也先处理已入队的回包。新到消息留到下一轮。
                    backlog = messages.qsize()
                    continue

            # MQTT 网络线程持续收包，主线程在两轮之间处理队列。
            wait = max(0, min(wake, next_report) - time.monotonic())
            try:
                message = messages.get(timeout=wait)
            except queue.Empty:
                backlog = 0
                continue
            if backlog:
                backlog -= 1
            raw = message["payload"]
            if raw not in pending:
                unrelated += 1
                continue
            group = json.loads(raw)["device"]
            times = pending[raw]
            if not times or message["received_at"] < times[0]:
                duplicates += len(group)
                continue
            delays.append((message["received_at"] - times.popleft()) * 1000)
            received += len(group)
            for device in group:
                covered.add(device["mac"])
                received_by_prefix[device["mac"][:5]] += 1
    finally:
        rc, mid = client.unsubscribe(topic)
        if rc:
            logger.warning(f"取消订阅 {topic} 请求失败，返回码 {rc}")
        else:
            logger.info(f"已提交取消订阅 {topic} 请求，MID {mid}")

    if sent != received:
        logger.warning(f"网关 {mac} 回收超时 {drain}s，仍缺 {sent-received} 条记录")
    if repeated:
        logger.warning(f"有 {repeated} 包与此前发送内容相同，重复、丢失及延迟按先发先收估算")
    result = {
        "MQTT各前缀回收记录": dict(received_by_prefix),
        "计划记录": total, "尝试包数": packet, "发送记录": sent, "接收记录": received,
        "发送失败记录": failed, "漏发记录": total - sent - failed,
        "重复记录": duplicates, "未匹配包": unrelated, "丢失记录": sent - received,
        "丢失率%": 100 * (sent - received) / sent if sent else 100,
        "未覆盖设备": len(devices) - len(covered), "覆盖设备": len(covered),
        "发送时长秒": elapsed, "发送达成率%": 100 * sent / total,
        "每秒发送记录": sent / elapsed, "每秒回收记录": received / elapsed,
        "单设备平均发送Hz": sent / elapsed / len(devices),
        "单设备平均回收Hz": received / elapsed / len(devices),
    }
    if delays:
        delays.sort()
        result["包延迟ms"] = {
            "平均": sum(delays) / len(delays), "最大": delays[-1],
            "P95": delays[math.ceil(len(delays) * 0.95) - 1],
            "P99": delays[math.ceil(len(delays) * 0.99) - 1],
        }
    logger.info(f"网关 {mac} 广播压测结束，统计 {result}")
    return result
