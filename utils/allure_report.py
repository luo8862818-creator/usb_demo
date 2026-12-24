"""所有产品共用的 Allure 结果采集、分组及独立 HTML 报告。"""

import os
import subprocess
from datetime import datetime

import pytest

from utils.logger import logger


def pytest_addoption(parser):
    logger.info("注册公共 Allure 报告配置")
    parser.addini("product_allure_dir", "自动保存 Allure 结果的根目录", default="")
    logger.info("已注册 product_allure_dir，命令行 --alluredir 优先")


@pytest.hookimpl(tryfirst=True)
def pytest_configure(config):
    logger.info("检查 Allure 插件及自动报告设置")
    base = config.getini("product_allure_dir").strip()
    if not base or config.option.collectonly or config.option.help or config.option.version:
        logger.info("本次未启用自动报告或仅查询 pytest 信息")
        return
    if not hasattr(config.option, "allure_report_dir"):
        logger.warning("未加载 allure-pytest，保留 pytest 原有执行流程")
        return
    if config.option.allure_report_dir:
        logger.info(f"使用外部指定的结果目录 {config.option.allure_report_dir}，由调用方管理报告")
        return

    # 先于 Allure 监听器分配独立批次，避免读取到上次测试的结果。
    results = config.rootpath / base / datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    try:
        results.mkdir(parents=True, exist_ok=False)
    except OSError:
        logger.exception(f"无法创建 {results}，跳过自动报告并保留测试流程")
        return
    config.option.allure_report_dir = str(results)
    config._product_allure_run = results
    logger.info(f"已启用 Allure，本批次结果目录 {results}")


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    """失败用例也生成报告，生成异常不改变测试退出码。"""
    config = session.config
    results = getattr(config, "_product_allure_run", None)
    if results is None or hasattr(config, "workerinput"):
        return
    logger.info(f"检查 Allure 结果 {results}，pytest 退出码 {exitstatus}")
    try:
        if not any(results.glob("*-result.json")):
            logger.info("本批次没有用例结果，跳过生成报告")
            return
        # 仅调用已安装的本地工具，运行测试时不下载依赖、不启动服务器或浏览器。
        reports = config.rootpath / "reports"
        executable = "allure.bat" if os.name == "nt" else "allure"
        cli = reports / "tools/node_modules/allure-commandline/dist/bin" / executable
        if not cli.is_file():
            logger.error(f"缺少 {cli}，请执行 npm.cmd ci --prefix reports/tools --ignore-scripts，原始结果已保留")
            return
        output = reports / "allure-report" / results.name
        index = output / "index.html"
        logger.info(f"生成 Allure 单文件报告 {index}，超时 120 秒")
        subprocess.run(
            [str(cli), "generate", str(results), "--single-file", "-o", str(output)],
            stdin=subprocess.DEVNULL, check=True, timeout=120,
        )
        if not index.is_file():
            logger.error(f"Allure 未生成预期文件 {index}")
            return
        logger.info(f"已生成 Allure 报告 {index}")
        terminal = config.pluginmanager.getplugin("terminalreporter")
        if terminal:
            terminal.write_line(f"Allure HTML: {index}")
    except Exception:
        logger.exception(f"生成 Allure 报告失败，原始结果保留在 {results}")


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_setup(item):
    # 等待 Allure 完成默认标题初始化。原始 setup 结果（包括失败或跳过）原样传递。
    yield
    if not item.config.pluginmanager.hasplugin("allure_listener"):
        return

    logger.info(f"设置 Allure 产品分组，测试文件 {item.path.name}")
    try:
        import allure

        # tests/<产品>/... 自动识别新产品，直接位于 tests 下的用例归入公共测试。
        relative = item.path.relative_to(item.config.rootpath)
        product = "公共测试"
        if len(relative.parts) >= 3 and relative.parts[0] == "tests":
            product = relative.parts[1]
        allure.dynamic.parent_suite(product)
        allure.dynamic.suite(item.path.stem)

        # 使用文档字符串首行作为展示标题，不改变 pytest 节点名、参数或执行顺序。
        doc = getattr(item.obj, "__doc__", None)
        if doc and doc.strip() and not getattr(item.obj, "__allure_display_name__", None):
            title = doc.strip().splitlines()[0]
            if hasattr(item, "callspec"):
                title = f"{title} [{item.callspec.id}]"
            allure.dynamic.title(title)
        logger.info(f"Allure 分组完成，产品 {product}，模块 {item.path.stem}")
    except Exception:
        logger.exception(f"设置 {item.path.name} 的 Allure 展示信息失败，保留原测试结果")
