import pytest

from utils.gateway_4g.sm02_ota_recovery import run_recovery
from utils.logger import logger


def test_sm02_ota_power_cycle(request):
    """按日志提示手动断开并恢复网关电源，等待目标广播后重新升级。"""
    count = len(request.session.items)
    logger.info(f"目标设备 OTA 网关断电恢复，本次选中 {count} 项，检查单独执行条件")
    # 断电会影响共用网关，混跑时在获取 MQTT 客户端前跳过。
    if count != 1:
        logger.warning(f"本次选中 {count} 项，跳过网关断电和目标设备刷写")
        pytest.skip("请单独运行 test_sm02_ota_power_cycle.py")

    from tests.gateway_4g.test_4g_ota import Test4GOta

    # 手动模式不调用继电器，也不向网关下发重启指令。
    logger.info("请保持网关供电，看到手动断电提示后再拔电源，目标设备保持通电")
    run_recovery(request.getfixturevalue, "manual_power_cycle", Test4GOta.check_results)
    logger.info("目标设备 OTA 网关断电恢复完成，上电后重新升级结果校验通过")
