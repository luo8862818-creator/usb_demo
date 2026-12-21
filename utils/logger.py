import logging
import os
import sys

from datetime import datetime
from pathlib import Path

# 目录和文件名共用启动时间，跨午夜运行时整次测试保存在同一个文件中。
START_TIME = datetime.now()
BASE_DIR = Path(__file__).resolve().parent.parent
LOG_DIR = BASE_DIR / "logs" / START_TIME.strftime("%Y-%m-%d")

os.makedirs(LOG_DIR, exist_ok=True)

# 日志文件
LOG_FILE = os.path.join(
    LOG_DIR,
    f"test_{START_TIME.strftime('%Y%m%d_%H%M%S')}.log"
)


# 创建 Logger
logger = logging.getLogger("mqtt_test")

logger.setLevel(logging.DEBUG)


# 控制台、文件和 pytest 共用以下默认格式，毫秒由 msecs 补齐三位。
LOG_FORMAT = (
    "[%(asctime)s.%(msecs)03d] [%(levelname)s] "
    "[%(threadName)s] [%(filename)s:%(lineno)d] "
    "[%(funcName)s] %(message)s"
)
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"
formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)


# 仅为控制台整行着色，最后重置颜色，避免影响下一条输出。
LEVEL_COLORS = {
    logging.DEBUG: "\033[96m",       # 亮青
    logging.INFO: "\033[92m",        # 亮绿
    logging.WARNING: "\033[93m",     # 亮黄
    logging.ERROR: "\033[91m",       # 亮红
    logging.CRITICAL: "\033[1;97;41m",  # 红底亮白
}


class ConsoleFormatter(logging.Formatter):
    def format(self, record):
        # 只包装已格式化的文本，不修改文件和 pytest 共用的记录。
        # 格式化过程中不能再次调用 logger，否则会递归触发自身。
        text = super().format(record)
        color = LEVEL_COLORS.get(record.levelno)
        if not color:
            return text
        return f"{color}{text}\033[0m"


# pytest 捕获、重定向及显式禁用颜色时保留纯文本。
console_stream = sys.stderr
console_formatter = formatter
if (
    console_stream
    and console_stream.isatty()
    and "NO_COLOR" not in os.environ
    and os.getenv("TERM") != "dumb"
):
    console_formatter = ConsoleFormatter(fmt=LOG_FORMAT, datefmt=LOG_DATE_FORMAT)
    if os.name == "nt":
        # 仅适配当前输出流，兼容旧版 Windows 控制台，不替换全局 stderr。
        try:
            from colorama import AnsiToWin32
        except ImportError:
            # 独立运行时若没有安装 colorama，仍允许正常输出纯文本。
            console_formatter = formatter
        else:
            console_stream = AnsiToWin32(console_stream).stream

console_handler = logging.StreamHandler(console_stream)
console_handler.setFormatter(console_formatter)


# 文件输出
file_handler = logging.FileHandler(
    LOG_FILE,
    encoding="utf-8"
)

file_handler.setFormatter(formatter)


# 注册 Handler
logger.addHandler(console_handler)

logger.addHandler(file_handler)
