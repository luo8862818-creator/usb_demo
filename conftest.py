import pytest

from config_loader import load_mqtt_config
from src.mqtt_client import connect_mqtt


@pytest.fixture(scope="session")
def mqtt_client():

    print("\n开始连接 MQTT")

    config = load_mqtt_config()
    client = connect_mqtt(config)

    yield client

    print("\n关闭 MQTT")

    client.disconnect()
    client.loop_stop()