def test_one(mqtt_client):
    print("执行测试一")
    assert mqtt_client.is_connected()


def test_two(mqtt_client):
    print("执行测试二")
    assert mqtt_client.is_connected()


def test_three(mqtt_client):
    print("执行测试三")
    assert mqtt_client.is_connected()