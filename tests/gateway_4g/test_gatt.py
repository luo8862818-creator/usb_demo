import re
import time
from datetime import datetime
from pathlib import Path

import pytest

from config_loader import load_yaml
from utils.gateway_4g.gatt import run_waveform, subscribe
from utils.gateway_4g.gatt_ota import run_ota
from utils.gateway_4g.gatt_report import build_rows, log_report
from utils.logger import logger


CONFIG = load_yaml("gateway_4g/gatt.yaml")["gatt"]


@pytest.fixture(scope="module")
def gatt_results(request):
    """仅收集本模块被选中的场景，失败或跳过时仍保留实际结果。"""
    start = datetime.now()
    groups = {}
    logger.info(f"开始 GATT 对照测试，时间 {start}，检查本模块选中的测试项")
    for item in request.session.items:
        if getattr(item, "module", None) is request.module:
            group = "SM02" if item.name == "test_gatt_write_notify" else "SC02"
            groups[group] = build_rows(group)
    logger.info(f"本次 GATT 测试分组 {list(groups)}")
    try:
        yield groups
    finally:
        # 汇总放在模块结束阶段，避免前一个用例断言失败导致报告丢失。
        log_report(start, groups, CONFIG)


def finish_group(rows):
    """对照结束后再断言，避免某个错误 UUID 能通信时中断后续验证。"""
    group = rows[0].group
    logger.info(f"{group} 核对错误 UUID 与正确配置结果，共 {len(rows)} 项")
    issues = []
    for index, row in enumerate(rows):
        if row.key and row.status != "SKIP":
            reference = rows[index + 1] if group == "SM02" else rows[-1]
            row.details["对照结果"] = f"{reference.status}，{reference.reason}"
            logger.info(f"{row.title} 实际 {row.status}，正确配置预期 PASS，实际 {reference.status}")
            if row.status == "PASS" and reference.status != "PASS":
                row.finish("FAIL", "正确 UUID 对照未通过，无法确认错误 UUID 是否生效")
            elif row.status == "PASS":
                row.finish("PASS", row.reason + "，正确配置验证通过")
        if row.status in ("BUG", "FAIL"):
            issues.append(f"[{row.status}] {row.title}：{row.reason}。{row.details.get('对照结果', '')}")
    if issues:
        message = f"{group} GATT 对照异常 {len(issues)} 项\n" + "\n".join(issues)
        logger.error(message)
        pytest.fail(message, pytrace=False)
    logger.info(f"{group} GATT 对照结束，未发现 BUG 或 FAIL")


def skip_rows(rows, reason):
    logger.warning(f"{rows[0].group} 未执行 {len(rows)} 项，原因 {reason}")
    for row in rows:
        row.finish("SKIP", reason)
    logger.info(f"{rows[0].group} 已记录全部跳过项")
    pytest.skip(reason)


def test_gatt_write_notify(gatt_results, request):
    """3.5.2.13 SM02 正常采集、三个单项反例及对应的恢复采集。"""
    rows = gatt_results["SM02"]
    options = CONFIG["waveform"]
    logger.info(f"开始 SM02 对照，错误 UUID 连接成功后监听 {options['listen_seconds']} 秒")
    if options["enabled"] is not True:
        skip_rows(rows, "gatt.yaml 已关闭 SM02 采集")
    try:
        config = load_yaml("gateway_4g/connect.yaml")
        gateway = config["gateway"]
        for key in ("listen_seconds", "log_interval", "disconnect_wait"):
            assert options[key] > 0, f"{key} 必须为正数"
        # 开关和参数通过后才申请连接，禁用的场景不占用 MQTT。
        mqtt_client = request.getfixturevalue("mqtt_client")
        responses = subscribe(mqtt_client, gateway["response_topic"])
        reports = subscribe(mqtt_client, gateway["data_topic"])
    except Exception as error:
        logger.exception("SM02 配置或订阅失败，未下发连接任务")
        rows[0].finish("FAIL", str(error))
        for row in rows[1:]:
            row.finish("SKIP", "采集准备失败")
        raise

    blocked = ""
    for index, row in enumerate(rows):
        # 恢复轮与前面的异常轮共用开关，不更改正常采集使用的配置。
        key = row.key
        if index and not key:
            key = rows[index - 1].key
        if blocked:
            row.finish("SKIP", blocked)
            continue
        if key and not CONFIG["invalid_uuid"][key]:
            row.finish("SKIP", f"{key} 反例已关闭")
            continue
        started = time.monotonic()
        try:
            run_waveform(mqtt_client, config, options, row, responses, reports)
        except Exception as error:
            logger.exception(f"{row.title} 准备或清理失败")
            if row.status == "BUG":
                row.finish("BUG", f"{row.reason}，另有清理异常 {error}")
            else:
                row.finish("FAIL", f"{row.reason}，{error}")
        finally:
            row.details["耗时"] = f"{time.monotonic()-started:.2f} 秒"
        if row.details.get("释放状态") == "未确认":
            blocked = "前一连接未确认释放，停止继续采集"
            row.details["后续处理"] = blocked
            logger.error(blocked)
    finish_group(rows)


def test_gatt_sc02_ota(gatt_results, request):
    """仅在显式选择本文件或该函数时，按三次反例、一次正例执行 SC02 升级。"""
    rows = gatt_results["SC02"]
    options = CONFIG["ota"]
    logger.info(f"检查 SC02 实机升级开关 {options['enabled']}，单任务上限 {options['timeout']} 秒")
    if options["enabled"] is not True:
        skip_rows(rows, "gatt.yaml 未开启 SC02 实机升级")
    # 即使 -k 只筛出本用例，也不能把目录级批量运行当成明确选择本文件。
    args = request.config.args
    if len(args) != 1 or Path(str(args[0]).split("::")[0]).resolve() != Path(__file__).resolve():
        skip_rows(rows, "请明确选择 test_gatt.py 或其 SC02 用例")
    if any(getattr(item, "module", None) is not request.module for item in request.session.items):
        skip_rows(rows, "不允许与其他模块一起刷写")
    if "SM02" in gatt_results:
        for previous in gatt_results["SM02"]:
            if previous.details.get("释放状态") == "未确认":
                skip_rows(rows, "前一采集任务未释放")
    try:
        config = load_yaml("gateway_4g/ota.yaml")
        settings = config["targets"]["SC02"]
        gateway = config["gateway"]
        if settings["enabled"] is not True:
            skip_rows(rows, "ota.yaml 未启用 SC02")
        assert options["target"] == "SC02" and options["timeout"] > 0, "仅支持 SC02，超时须为正数"
        interval = options["task_interval_seconds"]
        logger.info(f"SC02 相邻任务间隔预期为非负整数秒，实际 {interval!r}")
        assert type(interval) is int and interval >= 0, "task_interval_seconds 必须是非负整数"
        assert len(settings["device"]) == 1, "仅允许一台 SC02，禁止批量升级"
        mac = settings["device"][0]["mac"].replace(":", "")
        assert re.fullmatch("[0-9a-fA-F]{12}", mac), "SC02 MAC 格式错误"
        assert settings["url"], "缺少 SC02 固件地址"
        logger.info(f"SC02 目标确认，网关 {gateway['usbmac']}，设备 {mac}，共计划 {len(rows)} 个任务")
        topic = gateway["response_topic"].format(usbmac=gateway["usbmac"])
        mqtt_client = request.getfixturevalue("mqtt_client")
        messages = subscribe(mqtt_client, topic)
    except Exception as error:
        logger.exception("SC02 配置或订阅失败，未下发升级任务")
        rows[-1].finish("FAIL", str(error))
        for row in rows[:-1]:
            row.finish("SKIP", "OTA 准备失败")
        raise

    blocked = ""
    previous_task = None
    for row in rows:
        if blocked:
            row.finish("SKIP", blocked)
            continue
        if row.key and not CONFIG["invalid_uuid"][row.key]:
            row.finish("SKIP", f"{row.key} 反例已关闭")
            continue
        # 仅在下一项确实要执行时等待，首轮、跳过项和最后一轮结束后不额外等待。
        if previous_task and interval:
            logger.info(f"网关 {gateway['usbmac']}，SC02 {mac}，上一任务 {previous_task} 已结束，"
                        f"等待 {interval} 秒再执行 {row.title}")
            waiting_since = time.monotonic()
            time.sleep(interval)
            row.details["下发前等待"] = f"{time.monotonic() - waiting_since:.2f} 秒"
            logger.info(f"SC02 {mac} 已等待 {row.details['下发前等待']}，开始 {row.title}")
        previous_task = None
        started = time.monotonic()
        try:
            run_ota(mqtt_client, gateway, settings, messages, options["timeout"], row)
        except Exception as error:
            logger.exception(f"SC02 {row.title} 执行失败")
            row.finish("FAIL", str(error))
        finally:
            row.details["耗时"] = f"{time.monotonic()-started:.2f} 秒"
        if row.details.get("任务结束") is True:
            previous_task = row.details["taskId"]
        elif row.details.get("任务结束") is False:
            blocked = "上一 OTA 任务未确认结束，禁止继续升级"
            logger.error(blocked)
    finish_group(rows)
