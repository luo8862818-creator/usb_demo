import queue

from utils.logger import logger


def clear_queue(messages):
    """
    清理消息队列中的历史消息
    """

    count = 0

    while True:

        try:
            messages.get_nowait()

            count += 1

        except queue.Empty:
            break

    logger.debug(f"清理了 {count} 条历史消息")


def wait_message(messages, timeout=30):
    """
    等待 MQTT 消息

    timeout：最大等待时间
    """

    try:

        message = messages.get(timeout=timeout)



        return message

    except queue.Empty:

        logger.error(f"等待超时：{timeout} 秒内没有收到消息")

        return None