import pytest

from src.device import check_rssi, check_battery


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