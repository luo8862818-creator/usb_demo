import configparser
from pathlib import Path

import yaml

from utils.logger import logger

# 获取当前项目根目录
BASE_DIR = Path(__file__).resolve().parent

# 配置文件路径
CONFIG_FILE = BASE_DIR / "config" / "config.ini"


def load_mqtt_config():

    config = configparser.ConfigParser()

    # 读取配置文件
    config.read(CONFIG_FILE, encoding="utf-8")

    # 获取 MQTT 配置
    mqtt_config = config["mqtt"]

    return {
        "host": mqtt_config.get("host"),
        "port": mqtt_config.getint("port"),
        "username": mqtt_config.get("username"),
        "password": mqtt_config.get("password"),
        "keepalive": mqtt_config.getint("keepalive")
    }




def load_yaml(filename):

    # 拼接 YAML 文件路径
    file_path = BASE_DIR / "config" / filename

    logger.debug(f'路径是什么：{file_path}')

    # 读取 YAML
    with open(file_path, "r", encoding="utf-8") as file:

        data = yaml.safe_load(file)

    return data