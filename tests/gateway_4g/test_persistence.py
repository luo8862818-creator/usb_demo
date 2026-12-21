import pytest

from config_loader import load_yaml
from utils.gateway_4g.parameter_client import ParameterClient
from utils.gateway_4g.persistence import check_persistence
from utils.logger import logger
from utils.mqtt_client import subscribe_and_wait
from utils.mqtt_listener import clear_queue


CONFIG = load_yaml("gateway_4g/persistence.yaml")
PARAMETERS = load_yaml("gateway_4g/parameters.yaml")
REBOOT = load_yaml("gateway_4g/reboot.yaml")
GATEWAY = load_yaml("gateway_4g/broadcast.yaml")


@pytest.fixture
def persistence_clients(mqtt_client):
    mac = GATEWAY["gateway"]["usbmac"]
    logger.info(f"网关 {mac} 准备持久化测试，初始化 CONFIG 和 REBOOT 客户端")
    parameters = ParameterClient(mqtt_client, PARAMETERS, GATEWAY)
    control = ParameterClient(mqtt_client, REBOOT, GATEWAY)
    # 两个客户端共用广播队列，整个用例只订阅一次，恢复配置后再统一取消。
    subscribed = {}
    try:
        for client in (parameters, control):
            for topic, messages in client.queues.items():
                if topic in subscribed:
                    continue
                timeout = client.config["timeout"]
                logger.info(f"网关 {mac} 订阅 {topic}，等待确认，超时 {timeout} 秒")
                subscribe_and_wait(mqtt_client, topic, timeout=timeout)
                subscribed[topic] = messages
                clear_queue(messages)
                logger.info(f"网关 {mac} 已订阅 {topic} 并清空历史消息")
        yield parameters, control
    except Exception:
        logger.exception(f"网关 {mac} 持久化测试准备失败，已订阅 {list(subscribed)}")
        raise
    finally:
        for topic, messages in subscribed.items():
            mqtt_client.unsubscribe(topic)
            clear_queue(messages)
            logger.info(f"网关 {mac} 已请求取消订阅 {topic} 并清空队列")
        logger.info(f"网关 {mac} 持久化测试清理完成，共 {len(subscribed)} 个主题")


@pytest.mark.parametrize("field", CONFIG["values"] or [None])
def test_parameter_persistence(persistence_clients, field):
    parameters, control = persistence_clients
    logger.info(f"网关 {parameters.mac} 开始验证配置持久化，字段 {field}")
    skip_reason = check_persistence(parameters, control, CONFIG, field)
    if skip_reason is not None:
        pytest.skip(skip_reason)
    logger.info(f"网关 {parameters.mac} 参数 {field} 持久化通过，共 {CONFIG['reboot_count']} 轮")
