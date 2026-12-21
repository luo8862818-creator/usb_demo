from utils.logger import logger


class TestDevice:

    def test_01(self, func_data, class_data, module_data, session_data):
        logger.info("执行设备测试1")

        assert func_data["name"] == "function"

    def test_02(self, func_data, class_data, module_data, session_data):
        logger.info("执行设备测试2")

        assert class_data["name"] == "class"

    def test_03(self, func_data, class_data, module_data, session_data):
        logger.info("执行设备测试3")

        assert module_data["name"] == "module"


class TestMqtt:

    def test_01(self, func_data, class_data, module_data, session_data):
        logger.info("执行MQTT测试1")

        assert session_data["name"] == "session"

    def test_02(self, func_data, class_data, module_data, session_data):
        logger.info("执行MQTT测试2")

        assert session_data["name"] == "session"

    def test_03(self, func_data, class_data, module_data, session_data):
        logger.info("执行MQTT测试3")

        assert session_data["name"] == "session"


class TestLifecycle:
    # 测试方法前执行
    @classmethod
    def setup_method(self):
        logger.info("测试方法开始")

    # 测试方法之后执行
    @classmethod
    def teardown_method(self):
        logger.info("测试方法结束")

    def test_01(self):
        logger.info("执行测试一")
        assert True

    def test_02(self):
        logger.info("执行测试二")
        assert True
