import json
import queue
import re
import time
from copy import deepcopy

from utils.gateway_4g.connect_client import ConnectClient
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.ota import OtaParser


UUID_KEYS = ("service_uuid", "write_uuid", "notify_uuid")


def prepare_device(row, gateway, device):
    """只替换本轮副本的一个末位，保持 UUID 长度并避开原配置。"""
    settings = deepcopy(device)
    size = 32 if row.group == "SM02" else 4
    mac = device["mac"] if row.group == "SM02" else device["device"][0]["mac"]
    row.details.update({"网关": gateway["usbmac"], "设备": mac})
    logger.info(f"{row.title}，{row.details}，检查三项 UUID 均为 {size} 位十六进制")
    for key in UUID_KEYS:
        value = device[key]
        logger.info(f"{key} 实际 {value}")
        assert isinstance(value, str) and re.fullmatch("[0-9a-fA-F]{%d}" % size, value), f"{key} 格式错误"
    if row.key:
        original = device[row.key]
        used = {device[key].upper() for key in UUID_KEYS}
        for digit in "0123456789ABCDEF":
            candidate = original[:-1] + digit
            if candidate.upper() not in used:
                settings[row.key] = candidate
                break
        row.details["参数对照"] = f"{row.key} 正确 {original}，错误 {candidate}"
    row.details["Service / Write / Notify"] = " / ".join(settings[key] for key in UUID_KEYS)
    logger.info(f"{row.title} 参数准备完成，{row.details}")
    return settings


def subscribe(client, topic):
    logger.info(f"GATT 订阅 {topic}，等待 SUBACK 最多 10 秒")
    messages = get_topic_queue(client, topic)
    assert subscribe_and_wait(client, topic, timeout=10), f"订阅失败 {topic}"
    logger.info(f"GATT 已订阅 {topic}，队列 {messages.qsize()} 条，按任务或时间筛选")
    return messages


def read_messages(messages, deadline, task, interval=10, stats=None):
    """固定截止时间，持续有消息也按时记录进度；保留窗口内已经排队的报文。"""
    logger.info(f"{task} 开始监听，剩余 {deadline - time.monotonic():.2f} 秒")
    next_log = time.monotonic() + interval
    while True:
        now = time.monotonic()
        if now >= next_log:
            logger.info(f"{task} 仍在监听，剩余 {max(0, deadline-now):.1f} 秒，累计 {stats or {}}")
            next_log = now + interval
        try:
            message = messages.get(timeout=max(0, min(next_log, deadline) - now))
        except queue.Empty:
            if time.monotonic() >= deadline:
                break
            continue
        if message["received_at"] > deadline:
            break
        yield message["received_at"], json.loads(message["payload"])
    logger.info(f"{task} 监听窗口结束，累计 {stats or {}}")


def wait_invalid_start(messages, payload, timeout):
    """反例允许明确拒绝或连接成功。无回执、未知结果都不能作为拒绝。"""
    task = payload["taskId"]
    logger.info(f"等待 bcgstart，taskId={task}，预期 0 或 1，超时 {timeout} 秒")
    for stamp, response in read_messages(messages, time.monotonic() + timeout, task):
        if response.get("taskId") != task:
            continue
        body = response.get("data")
        if not isinstance(body, dict) or "action" not in body:
            body = response
        if body.get("action") != "bcgstart":
            continue
        result = str(body.get("result", response.get("result")))
        logger.info(f"taskId={task}，收到 bcgstart result={result}")
        assert result in ("0", "1"), f"bcgstart 回执异常 result={result}"
        return stamp, result
    raise AssertionError(f"bcgstart 回执超时，taskId={task}")


def observe_invalid(client, messages, sent, received, row, waveform, options):
    """成功回执后完整观察配置时长，拒绝后观察一个周期，均包含回执前数据。"""
    details = row.details
    duration = options["listen_seconds"]
    if details["连接结果"] == "0":
        duration = (waveform["interval_ms"] + waveform["tolerance_ms"]) / 1000
    task = f"{row.title} taskId={details['taskId']}"
    logger.info(f"{task}，回执后监听 {duration} 秒，预期目标波形 0 包")
    stats = {"收包数": 0, "有效帧": 0, "异常包": 0}
    details["波形统计"] = stats
    size = waveform["frame_bytes"]
    header = bytes.fromhex(waveform["frame_header"])
    frames = waveform["frames_per_report"]
    for stamp, packet in read_messages(messages, received + duration, task, options["log_interval"], stats):
        if stamp < sent or packet.get("usbmac") != details["网关"]:
            continue
        for item in packet["device"]:
            if not OtaParser.match_device(item, details["设备"]):
                continue
            stats["收包数"] += 1
            details.setdefault("首包距下发", f"{stamp-sent:.2f} 秒")
            raw = item.get("data")
            try:
                data = bytes.fromhex(raw) if isinstance(raw, str) else b""
            except ValueError:
                data = b""
            valid = 0
            for offset in range(0, len(data), size):
                frame = data[offset:offset + size]
                if len(frame) == size and frame.startswith(header):
                    valid += 1
            stats["有效帧"] += valid
            if not isinstance(raw, str) or len(raw) != size * frames * 2 or valid != frames:
                stats["异常包"] += 1
                logger.warning(f"{task}，异常波形，预期 {frames} 帧，实际 {valid} 有效帧")
            logger.info(f"{task}，收到目标数据，累计 {stats}，继续监听至窗口结束")

    details["回执后监听"] = f"{duration} 秒"
    logger.info(f"{task} 监听完成，预期 0 包，实际 {stats}")
    if stats["收包数"] > stats["异常包"]:
        row.finish("BUG", f"错误 UUID 预期无波形，实际收到 {stats['收包数'] - stats['异常包']} 包有效波形")
    elif stats["异常包"]:
        row.finish("FAIL", "错误 UUID 收到异常格式数据，无法确认正常波形")
    elif not client.is_connected():
        row.finish("FAIL", "监听结束时 MQTT 已断开，不能用零收包判断 UUID")
    else:
        row.finish("PASS", "观察期内未收到目标数据")


def run_waveform(client, config, options, row, responses, reports):
    """正常采集沿用原断言。每轮独立任务，未确认释放时禁止继续连接。"""
    gateway = config["gateway"]
    logger.info(f"{row.title}，网关 {gateway['usbmac']}，目标 {config['device']['mac']}")
    device = prepare_device(row, gateway, config["device"])
    waveform = config["waveform"]
    start = ConnectClient.build_payload(gateway, device, "bcgstart")
    stop = deepcopy(start)
    stop["data"]["action"] = "bcgstop"
    topic = gateway["downlink_topic"]
    task = start["taskId"]
    row.details["taskId"] = task
    sent = time.monotonic()
    assert ConnectClient.publish_command(client, topic, start), "bcgstart 发布失败"
    row.details["释放状态"] = "未确认"
    try:
        if row.key:
            received, result = wait_invalid_start(responses, start, gateway["timeout"])
        else:
            received = ConnectClient.wait_response(responses, start, gateway["timeout"])
            result = "1"
        row.details.update({"连接结果": result, "回执耗时": f"{received-sent:.2f} 秒"})
        logger.info(f"{task}，bcgstart 返回 {result}，耗时 {received-sent:.2f} 秒")
        if row.key:
            observe_invalid(client, reports, sent, received, row, waveform, options)
            if result == "0" and row.status == "PASS":
                row.details["释放状态"] = "明确拒绝且无数据"
        else:
            ConnectClient.check_waveform(reports, sent, received, gateway, device, waveform)
            count = waveform["report_count"]
            row.details["波形统计"] = f"{count} 包 / {count * waveform['frames_per_report']} 帧，结构和间隔通过"
            row.finish("PASS", "正确 UUID 波形接收正常")
    except Exception as error:
        logger.exception(f"{task} 采集或监听失败")
        row.finish("FAIL", str(error))
    finally:
        # 回执超时也尝试清理；停止失败不能覆盖已记录的波形证据。
        if row.details["释放状态"] == "未确认":
            logger.info(f"{task} 下发 bcgstop，等待回执 15 秒")
            assert ConnectClient.publish_command(client, topic, stop), "bcgstop 发布失败"
            stopped = ConnectClient.wait_response(responses, stop, 15)
            wait = options["disconnect_wait"]
            logger.info(f"{task} 断开后监听 {wait} 秒，预期 0 包")
            extra = ConnectClient.wait_data(reports, stopped, wait, gateway, device)
            assert extra is None, "断开后仍收到目标数据"
            row.details["释放状态"] = f"停止成功，{wait} 秒内 0 包"
    logger.info(f"{task} 本轮结束，{row.details}")
