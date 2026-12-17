import pytest

from config_loader import load_mqtt_config
from src.mqtt_client import connect_mqtt


@pytest.fixture(scope="class")
def mqtt_client():
    print("\n========== 建立 MQTT 连接 ==========")

    config = load_mqtt_config()
    client = connect_mqtt(config)

    yield client

    print("\n========== 关闭 MQTT 连接 ==========")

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
