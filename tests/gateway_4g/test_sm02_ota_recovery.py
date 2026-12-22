import pytest

from utils.gateway_4g.sm02_ota_recovery import run_recovery
from utils.logger import logger


@pytest.mark.parametrize("mode", [
    "reboot",
    pytest.param("power_cycle", marks=pytest.mark.skip(reason="继电器测试暂缓")),
])
def test_sm02_ota_recovery(request, mode):
    """SM02 传输中重启网关，收到新广播后重新升级。"""
    logger.info(f"SM02 OTA 中断恢复，方式 {mode}，本次选中 {len(request.session.items)} 项")
    # pytest 也会收集已标记跳过的继电器参数。允许整文件运行，混跑其他文件时避免刷写。
    for item in request.session.items:
        if item.path != request.node.path:
            logger.warning(f"同时选中了其他测试文件 {item.path}，跳过 SM02 OTA {mode}")
            pytest.skip("实机会重启并刷写，请单独运行 test_sm02_ota_recovery.py")
    logger.info(f"仅选中 SM02 OTA 恢复测试文件，允许执行 {mode}")
    # 仅单独执行时加载旧用例的静态校验方法，避免在本模块重复收集测试类。
    from tests.gateway_4g.test_4g_ota import Test4GOta

    run_recovery(request.getfixturevalue, mode, Test4GOta.check_results)
    logger.info(f"SM02 OTA 中断恢复校验通过，方式 {mode}")
