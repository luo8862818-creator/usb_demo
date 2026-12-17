import json


def check_device_online(status):
    if status == "online":
        return True
    else:
        return False


def check_battery(battery):
    if battery >= 20:
        return True
    else:
        return False


def check_rssi(rssi):
    return rssi >= -70


def normalize_mac(mac):
    return mac.replace(":", "").upper()


def filter_devices(payload, target_macs):
    # 1. 解析 JSON
    data = json.loads(payload)

    # 2. 获取设备列表
    devices = data["device"]

    # 3. 保存匹配的设备
    matched_devices = []

    # 4. 遍历设备
    for device in devices:

        mac = normalize_mac(device["mac"])

        if mac in target_macs:
            matched_devices.append(device)

    return matched_devices


