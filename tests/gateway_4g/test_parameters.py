import pytest

from config_loader import load_yaml
from utils.gateway_4g.parameter_client import ParameterClient
from utils.logger import logger
from utils.mqtt_client import subscribe_and_wait
from utils.mqtt_listener import clear_queue


CONFIG = load_yaml("gateway_4g/parameters.yaml")
BROADCAST = load_yaml("gateway_4g/broadcast.yaml")


@pytest.fixture
def parameters(mqtt_client):
    client = ParameterClient(mqtt_client, CONFIG, BROADCAST)
    subscribed = []
    try:
        for topic, messages in client.queues.items():
            logger.info(f"订阅 {topic}，等待确认，超时 {CONFIG['timeout']} 秒")
            try:
                subscribe_and_wait(mqtt_client, topic, timeout=CONFIG["timeout"])
            except Exception:
                logger.exception(f"参数测试订阅失败：{topic}")
                raise
            subscribed.append(topic)
            clear_queue(messages)
            logger.info(f"已订阅并清空历史消息：{topic}")
        yield client
    finally:
        for topic in subscribed:
            mqtt_client.unsubscribe(topic)
            clear_queue(client.queues[topic])
            logger.info(f"参数测试结束，已请求取消订阅并清空队列：{topic}")


def test_get_parameters(parameters):
    logger.info(f"读取网关 {parameters.mac} 全量配置")
    current = parameters.get()
    logger.info(f"网关 {parameters.mac} 配置读取完成，版本 {current['version']}")


@pytest.mark.parametrize("field", CONFIG["values"])
def test_set_parameter(parameters, field):
    logger.info(f"网关 {parameters.mac} 测试修改 {field}")
    original = parameters.get()
    settings = CONFIG["values"][field]
    value = settings["preferred"]
    if parameters.same_value(field, value, original[field]):
        value = settings["fallback"]
        logger.info(f"网关 {parameters.mac} 当前 {field} 已是首选值，检查备用值 {value!r}")
        if parameters.same_value(field, value, original[field]):
            # 在 try 之前跳过，避免 finally 再下发恢复原值的 SET。
            reason = (
                f"网关 {parameters.mac} 参数 {field}，首选值 {settings['preferred']!r} "
                f"和备用值 {value!r} 均与原值 {original[field]!r} 相同"
            )
            logger.info(f"{reason}，跳过当前用例，不下发设置和恢复指令")
            pytest.skip(reason)
    logger.info(f"网关 {parameters.mac} 参数 {field}，原值 {original[field]}，本次设置 {value}")
    try:
        parameters.set_and_check(field, value, original)
    finally:
        logger.info(f"网关 {parameters.mac} 恢复 {field}={original[field]}")
        parameters.set_and_check(field, original[field], original)
    logger.info(f"网关 {parameters.mac} 修改及恢复 {field} 验证通过")


@pytest.mark.parametrize("field,value", CONFIG["invalid"].items())
def test_invalid_parameter(parameters, field, value):
    logger.info(f"网关 {parameters.mac} 验证非法值 {field}={value}")
    original = parameters.get()
    try:
        parameters.set_and_check(field, value, original, invalid=True)
    except Exception:
        logger.warning(f"非法值验证异常，尝试恢复 {field}={original[field]}")
        parameters.set_and_check(field, original[field], original)
        raise
    logger.info(f"网关 {parameters.mac} 已拒绝 {field}={value}，配置及广播正常")
