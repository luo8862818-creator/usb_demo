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