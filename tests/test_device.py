import pytest

from src.device import check_device_online, check_battery, check_rssi


def test_device_online():
    result = check_device_online("dd")

    assert result is True


def test_battery_normal():
    res = check_battery(20)
    assert res is True


def test_battery_low():
    res = check_battery(10)
    assert res is True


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
def test_battery(battery, expected):

    result = check_battery(battery)

    assert result == expected




def test_rssi(rssi, expected):

    result = check_rssi(rssi)

    assert result == expected