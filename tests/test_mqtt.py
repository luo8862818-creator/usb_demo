import pytest


class TestMqtt:

    @pytest.fixture(autouse=True)
    def setup(self, mqtt_client):
        self.client = mqtt_client

    def test_connect(self):
        assert self.client.is_connected()

    def test_subscribe(self, mqtt_topic):
        print(f"测试主题：{mqtt_topic}")

        assert mqtt_topic is not None

    def test_receive(self):
        assert self.client.is_connected()

    def test_mqtt_port(self, mqtt_port):
        print(f"当前测试端口：{mqtt_port}")

        assert mqtt_port > 0
