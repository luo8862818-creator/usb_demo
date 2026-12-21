import time

from utils.gateway_4g.reboot import wait_broadcast
from utils.logger import logger


def reboot_and_wait(control, context):
    delay = control.config["delay_seconds"]["reboot"]
    timeout = control.config["recovery_timeout"]
    logger.info(f"{context}，下发 reboot 到 {control.downlink}，预期 result=1")
    reply = control.request("reboot", {}, 1)
    acknowledged = time.monotonic()
    context += f"，reboot taskId={reply['taskId']}"
    # 沿用重启用例的时间窗口，排除回执前和重启延迟期间入队的广播。
    since = acknowledged + delay
    logger.info(f"{context}，回执成功，延迟 {delay} 秒后等待 {control.topic}，超时 {timeout} 秒")
    received = wait_broadcast(control, since, since + timeout, context)
    logger.info(f"{context}，回执后 {received - acknowledged:.2f} 秒收到有效广播")


def check_saved_parameters(parameters, expected, field, context):
    logger.info(f"{context}，GET 回读，目标 {field}={expected[field]!r}，核对其余配置")
    current = parameters.get()
    differences = []
    for key in parameters.config["values"]:
        if not parameters.same_value(key, expected[key], current[key]):
            differences.append(f"{key} 预期 {expected[key]!r}，实际 {current[key]!r}")
    # 只报告服务器配置是否一致，避免在差异信息中输出连接凭据。
    if current["mqtt_server"] != expected["mqtt_server"]:
        differences.append("mqtt_server 与原配置不一致")
    assert not differences, f"{context}，持久化校验失败：{'；'.join(differences)}"
    logger.info(f"{context}，{field} 实际 {current[field]!r}，其余配置一致，开始校验新广播")
    parameters.check_broadcast(current, field)
    logger.info(f"{context}，配置回读及广播校验通过")


def restore_parameters(parameters, field, original):
    context = f"网关 {parameters.mac} 恢复 {field}={original[field]!r}"
    logger.info(f"{context}，下发 SET 并校验回读和广播")
    try:
        parameters.set_and_check(field, original[field], original)
    except Exception:
        logger.exception(f"{context} 失败，无法确认网关已恢复原始配置")
        raise
    logger.info(f"{context} 完成，回读及广播验证通过")


def check_persistence(parameters, control, config, field):
    context = f"网关 {parameters.mac}，持久化字段 {field}"
    logger.info(f"{context}，检查目标字段、重启次数和恢复选项")
    completed = 0
    restore_needed = False
    try:
        count = config["reboot_count"]
        restore = config["restore_original"]
        # 至少重启一次并回读，避免循环被跳过后误判为通过。
        logger.info(f"{context}，校验 reboot_count，预期为正整数，实际值={count!r}")
        assert type(count) is int and count >= 1, "reboot_count 必须是大于等于 1 的整数"
        assert isinstance(restore, bool), "restore_original 必须为 true 或 false"
        assert field in parameters.config["values"] and field != "mqtt_server", (
            f"请在 persistence.yaml 的 values 中配置可写参数，当前字段 {field}"
        )
        value = config["values"][field]
        assert value is not None, f"{field} 未填写目标值"
        logger.info(f"{context}，计划重启 {count} 次，恢复原值={restore}，GET 保存原始配置")
        original = parameters.get()
        logger.info(f"{context}，原值 {original[field]!r}，目标值 {value!r}")
        # 同值写入无法验证变更是否保存，在启用恢复逻辑前返回跳过原因。
        if parameters.same_value(field, value, original[field]):
            reason = f"{context}，目标值 {value!r} 与原值 {original[field]!r} 相同"
            logger.info(f"{reason}，跳过当前字段，不下发 SET、REBOOT 或恢复指令")
            return reason

        # 始终以 SET 前的快照和指定目标值为准，不能用上一轮回读覆盖预期。
        expected = original.copy()
        expected[field] = value
        logger.info(f"{context}，SET 写入 {value!r}，校验回执、全量回读和广播")
        # 即使 SET 回执超时，设备也可能已写入，因此从发送前开始负责恢复。
        restore_needed = restore
        parameters.set_and_check(field, value, original)
        logger.info(f"{context}，SET 验证通过，连续重启期间不再写入配置")
        for number in range(1, count + 1):
            step = f"{context}，第 {number}/{count} 轮"
            logger.info(f"{step}，重启后预期 {field}={value!r}")
            reboot_and_wait(control, step)
            check_saved_parameters(parameters, expected, field, step)
            completed += 1
            logger.info(f"{step} 通过，累计连续通过 {completed}/{count} 轮")
    except Exception:
        logger.exception(f"{context} 验证失败，已通过 {completed} 轮，停止后续重启")
        raise
    finally:
        if restore_needed:
            restore_parameters(parameters, field, original)
        elif not config.get("restore_original"):
            logger.info(f"{context}，未启用原值恢复，不下发恢复指令")
    logger.info(f"{context} 验证完成，连续通过 {completed}/{count} 轮，恢复原值={restore}")
    return None
