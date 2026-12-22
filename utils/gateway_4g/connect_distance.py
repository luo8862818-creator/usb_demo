import time

from utils.gateway_4g.connect_client import ConnectClient
from utils.logger import logger


def wait_connection(messages, payload, sent_at, timeout):
    """只在本轮连接窗口内接受成功回执。"""
    task = f"bcgstart，taskId={payload['taskId']}"
    deadline = sent_at + timeout
    logger.info(f"等待 {task}，从下发起最多 {timeout} 秒")
    while time.monotonic() < deadline:
        # 失败回执和超时均由原接口抛出断言，失败回执不提前结束本轮。
        remaining = deadline - time.monotonic()
        try:
            received_at = ConnectClient.wait_response(messages, payload, remaining)
        except AssertionError as error:
            logger.warning(f"{task} 未成功，剩余 {max(0, deadline - time.monotonic()):.2f} 秒，原因 {error}")
            continue
        if received_at <= deadline:
            logger.info(f"{task} 连接成功，耗时 {received_at - sent_at:.2f} 秒")
            return received_at
        break
    logger.warning(f"{task} 在 {timeout} 秒内未连接，准备停止本轮任务")
    return None


def check_first_report(messages, sent_at, gateway, device, waveform):
    """持续等待本轮目标设备首包，按配置验证全部波形帧。"""
    target = f"网关 {gateway['usbmac']}，设备 {device['mac']}"
    logger.info(f"等待首包，{target}，主题 {gateway['data_topic']}，无总超时，每 10 秒检查进度")
    # 固定本轮起点，保留先于成功回执到达的波形，避免分段等待时漏包。
    while True:
        window = time.monotonic() - sent_at + 10
        packet = ConnectClient.wait_data(messages, sent_at, window, gateway, device)
        if packet is not None:
            break
        logger.info(f"尚未收到首包，{target}，距下发 {time.monotonic() - sent_at:.1f} 秒，继续等待")

    received_at, raw = packet
    frames = waveform["frames_per_report"]
    size = waveform["frame_bytes"]
    header = waveform["frame_header"].upper()
    logger.info(f"收到首包，{target}，距下发 {received_at - sent_at:.2f} 秒，预期十六进制字符串，实际 {type(raw).__name__}")
    assert isinstance(raw, str), "首包 data 必须是十六进制字符串"
    assert frames > 0 and size > 0 and header, "帧数、帧长须为正数且帧头不能为空"
    expected = frames * size
    logger.info(f"首包预期 {frames} 帧，每帧 {size} 字节，共 {expected * 2} 个字符，实际 {len(raw)} 个")
    assert len(raw) == expected * 2, "首包字符数异常"
    data = bytes.fromhex(raw)
    assert len(data) == expected, f"首包预期 {expected} 字节，实际 {len(data)} 字节"
    # 按固定帧长定位每个帧头，避免只检查首帧。
    for index in range(frames):
        offset = index * size * 2
        actual = raw[offset:offset + len(header)].upper()
        logger.info(f"首包第 {index + 1} 帧，预期帧头 {header}，实际 {actual}")
        assert actual == header, f"第 {index + 1} 帧预期 {header}，实际 {actual}"
    logger.info(f"首包校验通过，{target}，共 {frames} 帧，实际 {len(data)} 字节")
