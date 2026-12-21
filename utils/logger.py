import logging
import os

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


# 日志格式
formatter = logging.Formatter(
    fmt="[%(asctime)s] [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)


# 控制台输出
console_handler = logging.StreamHandler()

console_handler.setFormatter(formatter)


# 文件输出
file_handler = logging.FileHandler(
    LOG_FILE,
    encoding="utf-8"
)

file_handler.setFormatter(formatter)


# 注册 Handler
logger.addHandler(console_handler)

logger.addHandler(file_handler)
