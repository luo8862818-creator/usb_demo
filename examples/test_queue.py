import queue
import time

from utils.logger import logger


def test_message_queue():

    # 1. 创建消息队列
    messages = queue.Queue()

    # 2. 模拟 MQTT 收到三条消息
    messages.put("设备 A")
    messages.put("设备 B")
    messages.put("设备 C")
    messages.put("设备 D")


    # 3. 获取第一条消息
    message = messages.get(timeout=3)

    time.sleep(4)
    logger.info(f"收到消息：{message}")

    # 4. 断言
    assert message == "设备 A"

    # 5. 查看剩余消息数量
    logger.info(f"剩余消息数量：{messages.qsize()}")
