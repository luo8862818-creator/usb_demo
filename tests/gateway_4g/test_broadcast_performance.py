import pytest

from config_loader import load_yaml
from utils.gateway_4g.broadcast_performance import run_broadcast_load
from utils.logger import logger


CONFIG = load_yaml("gateway_4g/broadcast_performance.yaml")


@pytest.mark.skipif(CONFIG["enabled"] is not True, reason="广播压测未启用")
def test_broadcast_performance(mqtt_client):
    gateway = load_yaml("gateway_4g/broadcast.yaml")["gateway"]
    mac = gateway["usbmac"]
    logger.info(f"网关 {mac} 广播压测，目标 {CONFIG['device_count']} 台 × {CONFIG['frequency_hz']} Hz")
    try:
        result = run_broadcast_load(mqtt_client, gateway, CONFIG)
        limits = {
            "发送失败记录": 0,
            "重复记录": 0,
            "未覆盖设备": 0,
            "丢失率%": CONFIG["max_loss_percent"],
        }
        errors = []
        for metric, limit in limits.items():
            actual = result[metric]
            logger.info(f"网关 {mac} {metric} 预期 <= {limit}，实际 {actual}")
            if actual > limit:
                errors.append(f"{metric} {actual} > {limit}")

        rate = result["发送达成率%"]
        minimum = CONFIG["min_rate_percent"]
        logger.info(f"网关 {mac} 发送达成率预期 >= {minimum}%，实际 {rate:.3f}%")
        if rate < minimum:
            errors.append(f"发送达成率 {rate}% < {minimum}%")
        assert not errors, "；".join(errors)
    except Exception:
        logger.exception(f"网关 {mac} 广播压测失败，主题 {gateway['broadcast_topic']}")
        raise
    logger.info(f"网关 {mac} 广播压测校验通过，统计 {result}")
