from utils.logger import logger


class TestDeviceData:

    def test_device_info(self, device_info):
        logger.info(f"设备MAC：{device_info['mac']}")
        logger.info(f"设备名称：{device_info['name']}")

        assert device_info["mac"] == "C4D104000086"
        assert device_info["name"] == "SM02"

    def test_device_battery(self, device_info):
        logger.info(f"设备电量：{device_info['battery']}")

        assert device_info["battery"] == 85

    def test_resource(self, test_resource):
        logger.info(f"当前资源状态：{test_resource['status']}")

        assert test_resource["status"] == "open"
