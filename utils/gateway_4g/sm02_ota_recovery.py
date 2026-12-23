import json
import queue
import re
import shutil
import subprocess
import time

from config_loader import load_yaml
from utils.gateway_4g.connect_client import ConnectClient
from utils.gateway_4g.parameter_client import ParameterClient
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.ota import OtaMonitor, OtaParser


def wait_device(control, mac, since, config, phase, *, after_reboot=False):
    timeout = config["broadcast_timeout"]
    deadline = since + timeout
    context = f"{phase}，网关 {control.mac}，目标设备 {mac}"
    logger.info(f"{context}，等待 {control.topic} 新广播，起点 {since:.3f}，超时 {timeout} 秒")
    next_log = time.monotonic() + 5
    seen_gateway = False
    required = 1
    consecutive = 0
    waiting_silence = after_reboot
    if after_reboot:
        required = config["required_broadcast_count"]
        duration = config["silence_duration"]
        quiet_until = since + duration
        deadline = since + config["silence_timeout"]
        logger.info(f"{context}，{config['silence_timeout']} 秒内须连续静默 {duration} 秒，"
                    f"随后等待连续 {required} 条目标广播")
    while time.monotonic() < deadline:
        if after_reboot and not control.client.is_connected():
            raise AssertionError(f"{context}，测试端 MQTT 断开，无法判断网关广播中断")
        if time.monotonic() >= next_log:
            logger.info(f"{context}，等待静默={waiting_silence}，连续目标广播 {consecutive}/{required}，"
                        f"剩余 {deadline - time.monotonic():.1f} 秒")
            next_log = time.monotonic() + 5
        # 按接收时间逐条处理队列，防止消费积压消息的耗时被误算为网关静默。
        wake_at = deadline
        if waiting_silence:
            wake_at = min(quiet_until, deadline)
        try:
            message = control.queues[control.topic].get(timeout=max(0, min(1, wake_at - time.monotonic())))
        except queue.Empty:
            message = None
        received = time.monotonic() if message is None else message["received_at"]
        # 静默结束后的第一帧也参与恢复判断，不清队列以免漏掉它。
        if waiting_silence and quiet_until <= deadline and received >= quiet_until:
            waiting_silence = False
            since = quiet_until
            deadline = since + timeout
            logger.info(f"{context}，已连续静默 {duration} 秒，结束时间 {since:.3f}，"
                        f"开始等待 {required} 条连续目标广播，超时 {timeout} 秒")
        if message is None or received > deadline:
            continue
        # 按 MQTT 接收时间过滤积压消息，不清空网关或设备的升级状态。
        if received < since or (received == since and (not after_reboot or waiting_silence)):
            continue
        try:
            data = json.loads(message["payload"])
        except json.JSONDecodeError:
            logger.warning(f"{context}，忽略非 JSON 广播")
            continue
        if not isinstance(data, dict) or data.get("usbmac") != control.mac:
            continue
        devices = data.get("device")
        if not isinstance(devices, list) or not devices:
            continue
        if waiting_silence:
            # 其他设备仍在上报也说明网关未静默，不能只看升级中的目标设备。
            quiet_until = received + duration
            logger.info(f"{context}，{received:.3f} 收到网关广播，静默重新计时至 {quiet_until:.3f}")
            continue
        if not seen_gateway:
            logger.info(f"{context}，收到网关广播，设备数 {len(devices)}，检查目标 MAC")
            seen_gateway = True
        for device in devices:
            if not isinstance(device, dict) or not OtaParser.match_device(device, mac):
                continue
            if not isinstance(device.get("adv"), str) or not device["adv"].strip():
                continue
            # 同一条 MQTT 消息内重复的 MAC 只能计一次。
            consecutive += 1
            logger.info(f"{context}，连续目标广播 {consecutive}/{required}，接收时间 {received:.3f}")
            if consecutive == required:
                logger.info(f"{context}，目标广播检查通过，共连续 {consecutive} 条")
                return device
            break
        else:
            if consecutive:
                logger.info(f"{context}，本条网关广播缺少有效目标数据，连续计数从 {consecutive} 清零")
                consecutive = 0
    if waiting_silence:
        raise AssertionError(f"{context}，未在 {config['silence_timeout']} 秒内观察到连续 {duration} 秒静默")
    raise AssertionError(f"{context}，等待目标广播超时，已见网关广播={seen_gateway}，连续 {consecutive}/{required}")


def cycle_power(relay, context):
    seconds = relay["off_seconds"]
    logger.info(f"{context}，继电器断电一次，保持 {seconds} 秒")
    # 即使断电命令超时，继电器也可能已经切换，仍须尝试恢复供电。
    try:
        subprocess.run(relay["off"], timeout=relay["timeout"], check=True)
        logger.info(f"{context}，断电命令成功，等待 {seconds} 秒")
        time.sleep(seconds)
    finally:
        logger.info(f"{context}，执行继电器上电，超时 {relay['timeout']} 秒")
        subprocess.run(relay["on"], timeout=relay["timeout"], check=True)
        logger.info(f"{context}，上电命令成功")


def send_and_watch(client, topic, messages, payload, config, timeout, check_results=None):
    mac = payload["device"][0]["mac"]
    model = payload["target"]
    context = f"网关 {payload['usbmac']}，{model} {mac}，taskId={payload['taskId']}"
    threshold = config["interrupt_percent"]
    monitor = OtaMonitor(model)
    logger.info(f"{context}，向 {topic} 下发 OTA，首次={check_results is None}，超时 {timeout} 秒")
    sent = ConnectClient.publish_command(client, topic, payload)
    assert sent, f"{context}，OTA 发布失败"
    if check_results is not None:
        # 第二次完全沿用原 OTA 的进度及结果检查，并执行原调用方的最终成功断言。
        target = mac.replace(":", "").upper()
        results = check_results(messages, payload, [target], timeout)
        result, _ = results[target]
        logger.info(f"{context}，预期 result=1，实际 {result}")
        assert result == "1", f"{context}，预期 result=1，实际 {result}"
        return

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            message = messages.get(timeout=max(0, min(5, deadline - time.monotonic())))
        except queue.Empty:
            logger.info(f"{context}，等待 OTA 回执，剩余 {deadline - time.monotonic():.1f} 秒")
            continue
        data = json.loads(message["payload"])
        if not OtaParser.match_task(data, payload["taskId"]):
            continue
        assert data.get("usbmac", payload["usbmac"]) == payload["usbmac"], f"{context}，网关不匹配"
        # 沿用原有缺省处理，回执携带型号时必须与本次下发一致。
        assert data.get("target", model) == model, f"{context}，预期型号 {model}，实际 {data.get('target')}"
        for field in ("downloadPercent", "transferPercent"):
            if type(data.get(field)) is int:
                data[field] = str(data[field])
        report = OtaParser.parse(data)
        logger.info(f"{context}，OTA 回执 {report}")
        if report["msg_type"] == "result":
            raise AssertionError(f"{context}，达到 {threshold}% 前任务已结束，result={report['result']}")

        assert report["msg_type"] == "progress", f"{context}，未知回执类型"
        download = OtaParser.parse_percent(report["download_percent"])
        assert download is not None, f"{context}，缺少下载进度"
        monitor.check_download_progress(download)
        transfer = OtaParser.parse_percent(report["transfer_percent"])
        # 下载进度不触发重启，只处理当前任务中目标设备的蓝牙透传进度。
        if transfer is None:
            continue
        assert OtaParser.match_device(data, mac), f"{context}，透传 MAC 错误 {report['mac']}"
        monitor.check_transfer_progress(transfer)
        logger.info(f"{context}，transferPercent={transfer}%，中断阈值 {threshold}%")
        if transfer >= threshold:
            assert transfer < 100, f"{context}，传输已结束，错过中断窗口"
            logger.info(f"{context}，首次达到中断阈值，透传进度 {transfer}%")
            return
    raise AssertionError(f"{context}，等待透传达到 {threshold}% 超时，最后进度 {monitor.transfer_history[-1:]}")


def run_recovery(get_fixture, mode, check_results):
    context = f"设备 OTA 恢复，方式 {mode}"
    logger.info(f"{context}，读取独立配置并检查实机参数")
    subscribed = []
    try:
        config = load_yaml("gateway_4g/sm02_ota_recovery.yaml")
        ota = load_yaml("gateway_4g/ota.yaml")
        reboot = load_yaml("gateway_4g/reboot.yaml")
        broadcast = load_yaml("gateway_4g/broadcast.yaml")
        gateway = ota["gateway"]
        # 旧配置保持 SM02。首次下发和重试使用同一型号，禁止误选网关自身。
        model = config.get("target", "SM02")
        context += f"，型号 {model}"
        logger.info(f"{context}，从 ota.yaml 读取单台设备和固件配置")
        assert model in ("SC02", "SM02"), f"恢复测试仅支持 SC02 或 SM02，实际 {model}"
        settings = ota["targets"][model]
        assert mode in ("reboot", "power_cycle", "manual_power_cycle"), mode
        assert settings["enabled"] is True and len(settings["device"]) == 1, f"请启用且仅配置一台 {model}"
        mac = settings["device"][0]["mac"]
        assert re.fullmatch("[0-9a-fA-F]{12}", mac.replace(":", "")), mac
        usbmac = gateway["usbmac"]
        context += f"，网关 {usbmac}，目标 {mac}"
        assert broadcast["gateway"]["usbmac"] == usbmac, f"{context}，广播网关不一致"
        assert broadcast["gateway"]["broadcast_topic"] == gateway["broadcast_topic"].format(usbmac=usbmac)
        threshold = config["interrupt_percent"]
        logger.info(f"{context}，预期中断百分比 1~99，实际 {threshold}，检查透传阈值和超时配置")
        assert type(threshold) is int and 1 <= threshold <= 99, threshold
        assert config["broadcast_timeout"] > 0 and settings["timeout"] > 0
        manual = mode == "manual_power_cycle"
        if manual:
            logger.info(f"{context}，透传达到 {threshold}% 时将提示手动断电，请准备操作网关电源")
        if mode == "reboot" or manual:
            required = config["required_broadcast_count"]
            logger.info(f"{context}，静默 {config['silence_duration']} 秒，超时 {config['silence_timeout']} 秒，"
                        f"恢复后预期连续 {required} 条广播")
            assert 0 < config["silence_duration"] <= config["silence_timeout"], "静默窗口配置无效"
            assert type(required) is int and required > 0, "连续广播条数必须为正整数"
        if mode == "power_cycle":
            relay = config["relay"]
            assert relay["timeout"] > 0 and relay["off_seconds"] > 0
            for action in ("off", "on"):
                command = relay[action]
                assert isinstance(command, list) and command and all(isinstance(v, str) for v in command), action
                assert shutil.which(command[0]), f"找不到继电器 {action} 程序"
            assert relay["off"] != relay["on"], "继电器开关命令重复"

        # 配置不完整时不连接 MQTT。先创建所有队列再订阅，避免回调遍历时新增主题。
        client = get_fixture("mqtt_client")
        control = ParameterClient(client, reboot, broadcast)
        response = gateway["response_topic"].format(usbmac=usbmac)
        downlink = gateway["downlink_topic"].format(usbmac=usbmac)
        messages = get_topic_queue(client, response)
        topics = [control.topic, response]
        if mode == "reboot":
            topics.append(control.response)
        for topic in topics:
            logger.info(f"{context}，订阅 {topic}，超时 10 秒")
            subscribe_and_wait(client, topic, timeout=10)
            subscribed.append(topic)
            logger.info(f"{context}，已订阅 {topic}")

        payload = OtaParser.build_payload(gateway, dict(settings, target=model))
        wait_device(control, mac, time.monotonic(), config, "升级前")
        send_and_watch(client, downlink, messages, payload, config, settings["timeout"])
        phase = "重启后"
        if manual:
            # 从提示时刻开始观察静默，避免把拔电前仍在上报的广播直接当成恢复。
            phase = "手动断电恢复"
            logger.warning(f"【请立即手动断电】{context}，透传已达到 {threshold}% 阈值！"
                           f"请拔掉网关电源，保持至少 {config['silence_duration']} 秒后重新上电，目标设备保持通电")
            since = time.monotonic()
        elif mode == "reboot":
            # 从成功回执起观察静默，不能跳过最初几秒仍在上报的广播。
            reply = control.request("reboot", {}, 1)
            since = time.monotonic()
            logger.info(f"{context}，reboot taskId={reply['taskId']}，result=1")
        else:
            cycle_power(relay, context)
            since = time.monotonic()
        wait_device(control, mac, since, config, phase, after_reboot=mode == "reboot" or manual)
        # 新任务只更换 taskId，原设备、固件及 UUID 保持一致，不发送清除或取消指令。
        retry = OtaParser.build_payload(gateway, dict(settings, target=model))
        send_and_watch(client, downlink, messages, retry, config, settings["timeout"], check_results)
        logger.info(f"{context}，重启后 OTA 升级通过，taskId={retry['taskId']}")
    except Exception:
        logger.exception(f"{context}，恢复测试失败")
        raise
    finally:
        for topic in subscribed:
            client.unsubscribe(topic)
            logger.info(f"{context}，已请求取消订阅 {topic}")
