import json
import queue
import re
import time
from collections import Counter

from utils.logger import logger


def count_packet_devices(message, number, mattress_prefix, clothing_prefix):
    """按设备条目分类，返回原始条数、有效 MAC 和未知 MAC 的出现次数。"""
    logger.info(f"开始统计第 {number} 包，接收时间 {message['received_at']}")
    try:
        data = json.loads(message.get("payload"))
    except (ValueError, TypeError) as error:
        logger.warning(f"第 {number} 包 JSON 解析失败，跳过该包：{error}")
        return None

    # 结构错误不能算作零台，空列表则是有效的零台样本。
    if not isinstance(data, dict) or not isinstance(data.get("device"), list):
        logger.warning(f"第 {number} 包缺少有效的 device 列表，跳过该包")
        return None

    devices = data["device"]
    mac_counts = Counter()
    unknown = Counter()
    mattress = clothing = invalid = 0
    for index, device in enumerate(devices, start=1):
        mac = device.get("mac") if isinstance(device, dict) else None
        # 统一大小写和分隔符，避免同一设备被重复识别。
        normalized = ""
        if isinstance(mac, str):
            normalized = mac.strip().replace(":", "").replace("-", "").upper()
        if not re.fullmatch(r"[0-9A-F]{12}", normalized):
            invalid += 1
            logger.warning(f"第 {number} 包第 {index} 条设备 MAC 缺失或格式错误")
            continue

        mac_counts[normalized] += 1
        if normalized.startswith(mattress_prefix):
            mattress += 1
        elif normalized.startswith(clothing_prefix):
            clothing += 1
        else:
            unknown[normalized] += 1

    duplicates = []
    for mac, count in mac_counts.items():
        if count > 1:
            duplicates.append(mac)
    logger.info(
        f"第 {number} 包网关 {data.get('usbmac')}，设备总数 {len(devices)}，"
        f"有效 MAC 去重后 {len(mac_counts)} 台，床垫 {mattress} 条，服装 {clothing} 条，"
        f"未知 {sum(unknown.values())} 条，未知 MAC 及次数 {dict(unknown)}，"
        f"无效 MAC {invalid} 条，重复 MAC {duplicates}"
    )
    return len(devices), mac_counts, unknown


def collect_device_counts(messages, duration, prefixes):
    """按 MQTT 回调时间统计窗口内的广播，不检查广播间隔。"""
    logger.info(f"开始等待设备广播，监听 {duration} 秒，分类前缀 {prefixes}")
    mattress = prefixes["mattress"].replace(":", "").replace("-", "").upper()
    clothing = prefixes["clothing"].replace(":", "").replace("-", "").upper()
    distribution = Counter()
    all_macs = set()
    unknown = Counter()
    received = 0
    start = time.monotonic()
    end = start + duration
    while True:
        # 每次最多等待 30 秒。到期后以非阻塞方式取完窗口内已入队的包。
        remaining = max(0, end - time.monotonic())
        try:
            message = messages.get(timeout=min(30, remaining))
        except queue.Empty:
            if time.monotonic() >= end:
                break
            logger.info(f"仍在等待设备广播，已收 {received} 包，剩余 {end - time.monotonic():.1f} 秒")
            continue

        if message["received_at"] < start:
            continue
        if message["received_at"] > end:
            break
        received += 1
        result = count_packet_devices(message, received, mattress, clothing)
        if result is None:
            continue
        size, mac_counts, packet_unknown = result
        distribution[size] += 1
        all_macs.update(mac_counts)
        unknown.update(packet_unknown)

    valid = sum(distribution.values())
    logger.info(
        f"设备数量统计结束，监听 {duration} 秒，共收 {received} 包，"
        f"可统计 {valid} 包，跳过 {received - valid} 包，空列表 {distribution[0]} 包，"
        f"累计有效设备去重 {len(all_macs)} 台，未知 MAC 去重 {len(unknown)} 台，"
        f"未知共 {sum(unknown.values())} 条，未知 MAC 及次数 {dict(unknown)}"
    )
    if not valid:
        logger.warning(f"监听 {duration} 秒未获得可统计的广播，收到 {received} 包，无法计算均值")
        return

    total = 0
    for size in sorted(distribution):
        total += size * distribution[size]
        logger.info(f"单包设备数量分布：{size} 条的广播共 {distribution[size]} 包")
    logger.info(f"单包设备最少 {min(distribution)} 条，最多 {max(distribution)} 条，平均 {total / valid:.2f} 条")
