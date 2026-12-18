import pytest

from utils.logger import logger


@pytest.mark.parametrize(
    "mac",
    [
        "C4D104000086",
        "C4D104000087",
        "C4D104000088"
    ]
)
def test_mac(mac):

    logger.info(f"当前测试设备：{mac}")

    assert len(mac) == 12