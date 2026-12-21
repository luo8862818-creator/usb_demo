import json

import pytest

from utils.device import check_rssi, check_battery, filter_devices
from utils.logger import logger


class TestDevice:

    # RSSI 测试
    @pytest.mark.parametrize(
        "rssi, expected",
        [
            (-40, True),
            (-60, True),
            (-70, True),
            (-85, False),
            (-95, False)
        ]
    )
    def test_rssi(self, rssi, expected):

        result = check_rssi(rssi)

        assert result == expected

    # 电量测试
    @pytest.mark.parametrize(
        "battery, expected",
        [
            (100, True),
            (80, True),
            (50, True),
            (20, True),
            (10, False),
            (0, False)
        ],
        ids=[
            "电量满格",
            "电量充足",
            "电量正常",
            "电量临界值",
            "电量不足",
            "电量为零"
        ]
    )
    def test_battery(self, battery, expected):

        result = check_battery(battery)

        assert result == expected




TARGET_MAC = [
    "C4D104000086",
    "C4D104000087"
]


@pytest.fixture
def mqtt_payload():

    data = {
        "usbmac": "4851FFFFFF01",
        "device": [
            {
                "mac": "c4:d1:04:00:00:86",
                "rssi": "-65",
                "blename": "SM02"
            },
            {
                "mac": "c4:d1:04:00:00:87",
                "rssi": "-70",
                "blename": "SM02"
            },
            {
                "mac": "c4:d1:04:00:00:88",
                "rssi": "-75",
                "blename": "SM02"
            }
        ]
    }

    return json.dumps(data)


class TestBroadcast:

    def test_filter_mac(self, mqtt_payload):

        result = filter_devices(
            mqtt_payload,
            TARGET_MAC
        )

        logger.info(f"匹配设备数量：{len(result)}")

        for device in result:
            logger.info(f"设备 MAC：{device['mac']}")

        assert len(result) == 2

    def test_filter_no_mac(self, mqtt_payload):
        result = filter_devices(
            mqtt_payload,
            ["AAAAAAAAAAAA"]
        )

        assert len(result) == 0



