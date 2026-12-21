import pytest

from config_loader import load_yaml
from utils.gateway_4g.reboot import check_reboot
from utils.logger import logger


CONFIG = load_yaml("gateway_4g/reboot.yaml")
GATEWAY = load_yaml("gateway_4g/broadcast.yaml")


@pytest.mark.parametrize("action", ["reboot", "reset_all"])
def test_gateway_reboot(mqtt_client, action):
    mac = GATEWAY["gateway"]["usbmac"]
    logger.info(f"2.17 网关 {mac} 开始测试 REBOOT，action={action}")
    if action == "reset_all" and CONFIG["enable_reset_all"] is not True:
        logger.warning(f"网关 {mac} 未开启恢复出厂测试，跳过 {action}")
        pytest.skip("恢复出厂会清空配置，需显式开启 enable_reset_all")
    check_reboot(mqtt_client, action, CONFIG, GATEWAY)
    logger.info(f"2.17 网关 {mac} REBOOT 测试通过，action={action}")
