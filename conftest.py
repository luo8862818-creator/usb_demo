import queue

import pytest

from config_loader import load_mqtt_config
from utils.mqtt_client import connect_mqtt


@pytest.fixture(scope="class")
def mqtt_client():
    logger.debug("========== 建立 MQTT 连接 ==========")

    config = load_mqtt_config()
    client = connect_mqtt(config)

    yield client

    logger.debug("========== 关闭 MQTT 连接 ==========")

    client.disconnect()
    client.loop_stop()


@pytest.fixture(
    params=[
        "广播主题",
        "配置响应主题",
        "OTA响应主题"
    ]
)
def mqtt_topic(request, mqtt_client):
    topic = request.param

    print(f"\n当前订阅主题：{topic}")

    result, mid = mqtt_client.subscribe(topic)

    assert result == 0, f"订阅请求提交失败：{topic}"

    return topic


@pytest.fixture(params=[1883, 1884, 1885])
def mqtt_port(request):
    return request.param


@pytest.fixture
def device_data():
    return {
        "mac": "C4D104000086",
        "name": "SM02",
        "battery": 90
    }


# 2. 处理设备数据
@pytest.fixture
def device_info(device_data):
    print("\n开始处理设备数据")

    # 获取设备 MAC
    mac = device_data["mac"]

    # 获取设备名称
    name = device_data["name"]

    # 修改设备电量
    device_data["battery"] = 85

    return device_data


@pytest.fixture(scope="function")
def func_data():
    print("\n执行 function")
    return {"name": "function"}


@pytest.fixture(scope="class")
def class_data():
    print("\n执行 class")
    return {"name": "class"}


@pytest.fixture(scope="module")
def module_data():
    print("\n执行 module")
    return {"name": "module"}


@pytest.fixture(scope="session")
def session_data():
    print("\n执行 session")
    return {"name": "session"}



@pytest.fixture
def test_resource():

    print("\n========== 测试开始 ==========")

    resource = {
        "status": "open"
    }

    yield resource

    resource["status"] = "closed"

    print("\n========== 测试结束 ==========")



@pytest.fixture
def mqtt_messages(mqtt_client):

    return mqtt_client.user_data_get()["messages"]

from utils.logger import logger


#pytest跑之前hook
def pytest_runtest_logstart(nodeid, location):

    logger.info(f"开始执行：{nodeid}")


#报告阶段hook
def pytest_runtest_logreport(report):

    if report.when == "call":

        if report.passed:

            logger.info(f"测试通过：{report.nodeid}")

        elif report.failed:

            logger.error(f"测试失败：{report.nodeid}")

            logger.error(f"失败原因：{report.longrepr}")

        elif report.skipped:

            logger.warning(f"测试跳过：{report.nodeid}")