import json
import time

from utils.gateway_4g.gatt import prepare_device, read_messages
from utils.logger import logger
from utils.ota import OtaMonitor, OtaParser, OtaState


def classify_result(row, monitor, data):
    """仅按可观察的下载和传输阶段判断，不推断固件内部错误码。"""
    result = data["result"]
    state = monitor.update_result(data)
    history = monitor.download_history
    transfers = monitor.transfer_history
    logger.info(f"{row.title}，预期下载达到 100%，实际 {history}，透传 {transfers}，结果 {result}，{state.value}")
    row.details["结束状态"] = state.value
    # 首次下载上报允许直接为 100%。只有最终成功回执、没有正向透传进度时仍不能通过。
    if not history or history[-1] != 100:
        row.finish("FAIL", "未观察到下载进度达到 100%，无法判定 GATT")
    elif result == "1":
        if state != OtaState.COMPLETED or not transfers or transfers[-1] <= 0:
            row.finish("FAIL", "成功回执缺少大于 0% 的透传进度或最终进度不足，检查是否跳过同版升级")
        elif row.key:
            row.finish("BUG", "错误 UUID 预期无法升级，实际透传 100% 且升级成功")
        else:
            row.finish("PASS", "正确 UUID 下载、透传均达 100%，升级成功")
    elif not row.key:
        row.finish("FAIL", f"正确 UUID 升级失败，{state.value}")
    elif state != OtaState.TRANSFER_FAILED:
        row.finish("FAIL", "升级失败阶段不明确，无法验证 UUID")
    elif monitor.last_transfer_percent or data.get("transferPercent") not in ("0", "0%", None):
        row.finish("FAIL", "错误 UUID 出现透传进度后失败，需核查实际失败阶段")
    elif not transfers and data.get("transferPercent") is None:
        # 仅有下载完成和通用失败码时，不能排除标签离线等原因。
        row.finish("FAIL", "没有设备透传进度，无法确认失败阶段")
    else:
        row.finish("PASS", "下载完成后透传失败，未见正进度")
    logger.info(f"{row.title}，判定完成 {row.status}，{row.reason}")


def run_ota(client, gateway, settings, messages, timeout, row):
    """每轮只升级一台 SC02，按任务、目标和设备过滤回执。"""
    logger.info(f"准备 {row.title}，网关 {gateway['usbmac']}，SC02 等待上限 {timeout} 秒")
    device = prepare_device(row, gateway, settings)
    device["target"] = "SC02"
    payload = OtaParser.build_payload(gateway, device)
    task = payload["taskId"]
    monitor = OtaMonitor("SC02")
    topic = gateway["downlink_topic"].format(usbmac=gateway["usbmac"])
    row.details.update({"taskId": task, "任务结束": False, "下载进度": "未上报", "透传进度": "未上报"})
    logger.info(f"{row.title}，SC02 {row.details['设备']}，taskId={task}，向 {topic} 发布，预期 rc=0")
    # 固件地址可能带鉴权参数，仅记录主题和任务，不输出完整指令。
    deadline = time.monotonic() + timeout
    info = client.publish(topic, json.dumps(payload, ensure_ascii=False), qos=1)
    logger.info(f"SC02 taskId={task}，实际 rc={info.rc}，MID={info.mid}，等待下载、透传及最终回执")
    assert info.rc == 0, f"OTA 发布失败 rc={info.rc}"
    for _, data in read_messages(messages, deadline, task):
        if not OtaParser.match_task(data, task):
            continue
        assert data.get("usbmac") == gateway["usbmac"], "OTA 网关缺失或不匹配"
        assert data.get("target", "SC02") == "SC02", "OTA 目标不匹配"
        kind = data.get("msgType")
        assert kind in ("progress", "result"), f"未知 OTA 消息类型 {kind}"
        if data.get("mac"):
            assert OtaParser.match_device(data, row.details["设备"]), "OTA 回执设备不匹配"
        # 下载进度可以不带设备 MAC，透传及单台结果必须匹配目标。
        for field in ("downloadPercent", "transferPercent"):
            if type(data.get(field)) is int:
                data[field] = str(data[field])
        report = OtaParser.parse(data)
        download = OtaParser.parse_percent(report["download_percent"])
        transfer = OtaParser.parse_percent(report["transfer_percent"])
        result = str(report["result"])
        logger.info(f"SC02 taskId={task}，{kind} 下载 {download}，透传 {transfer}，结果 {result}，预期进度 0~100 不倒退")
        if kind == "result":
            assert result in ("0", "1"), f"未知升级结果 {result}"
            assert data.get("mac") or result == "0", "升级成功回执缺少设备 MAC"
            row.details.update({"任务结束": True, "升级回执": result})
            row.details["设备升级结果"] = "设备返回成功" if result == "1" else "设备返回失败"
            if not data.get("mac"):
                # 网关整批失败不能作为标签拒绝错误 UUID 的证据。
                row.details["设备升级结果"] = "未收到设备级结果"
                if download is not None:
                    row.details["下载进度"] = f"{download}%"
                if download == 0 and transfer is None and not monitor.transfer_history:
                    row.details["结束状态"] = "任务提前失败"
                    row.finish("FAIL", "任务提前失败，下载 0%、无设备 MAC、无透传进度，无法验证 GATT")
                else:
                    row.finish("FAIL", "整批任务失败，未收到目标设备结果")
                logger.warning(f"SC02 taskId={task}，网关 result=0，{row.reason}")
                return
        if download is not None:
            row.details["下载进度"] = f"{download}%"
        if transfer is not None:
            row.details["透传进度"] = f"{transfer}%"
            assert data.get("mac") and download == 100, "透传时设备 MAC 缺失或下载未到 100%"
            assert 0 <= transfer <= 100, "透传进度越界"
            if monitor.last_transfer_percent is not None:
                assert transfer >= monitor.last_transfer_percent, "透传进度倒退"

        if kind == "progress":
            assert download is not None, "缺少下载进度"
            monitor.check_download_progress(download)
            if transfer is not None:
                monitor.check_transfer_progress(transfer)
            continue

        # 终态不能代替真实的下载及透传过程，避免同版跳过时误判成功。
        assert download is not None and 0 <= download <= 100, "最终下载进度缺失或越界"
        if monitor.last_download_percent is not None:
            assert download >= monitor.last_download_percent, "最终下载进度倒退"
        classify_result(row, monitor, dict(data, target="SC02", result=result))
        logger.info(f"SC02 taskId={task}，任务已结束，{row.status}，{row.reason}")
        return
    raise AssertionError(f"OTA taskId={task} 等待最终回执超过 {timeout} 秒，禁止继续刷写")
