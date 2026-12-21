import uuid
from enum import Enum


class OtaParser:

    @staticmethod
    def parse(data):
        return {
            "task_id": data.get("taskId"),
            "usbmac": data.get("usbmac"),
            "target": data.get("target"),
            "mac": data.get("mac"),
            "msg_type": data.get("msgType"),
            "download_percent": data.get("downloadPercent"),
            "transfer_percent": data.get("transferPercent"),
            "result": data.get("result")
        }

    @staticmethod
    def match_task(data, task_id):
        return data.get("taskId") == task_id

    @staticmethod
    def match_device(data, target_mac):
        mac = data.get("mac")

        if not mac:
            return False

        return mac.replace(":", "").upper() == (
            target_mac.replace(":", "").upper()
        )

    @staticmethod
    def parse_percent(value):

        if value is None:
            return None

        return int(value.replace("%", ""))

    @staticmethod
    def build_payload(gateway, device):

        return {
            "taskId": str(uuid.uuid4()),
            "usbmac": gateway["usbmac"],
            "target": device["target"],
            "device": device["device"],
            "uuid_type": device["uuid_type"],
            "service_uuid": device["service_uuid"],
            "notify_uuid": device["notify_uuid"],
            "write_uuid": device["write_uuid"],
            "url": device["url"]
        }


class OtaMonitor:

    def __init__(self, target):
        self.target = target
        self.download_history = []

        self.transfer_history = []

        self.state = OtaState.WAITING
        self.last_download_percent = None
        self.last_download_percent = None

        self.last_transfer_percent = None

    def update_download(self, percent):

        if percent == self.last_download_percent:
            return False

        self.last_download_percent = percent

        self.download_history.append(percent)

        if percent < 100:
            self.state = OtaState.DOWNLOADING

        return True

    def update_transfer(self, percent):

        self.transfer_history.append(percent)

        self.state = OtaState.TRANSFERRING

    def update_result(self, data):

        result = data.get("result")

        download = OtaParser.parse_percent(
            data.get("downloadPercent")
        )

        transfer = OtaParser.parse_percent(
            data.get("transferPercent")
        )

        target = data.get("target")

        if result == "1":

            if download != 100:
                self.state = OtaState.INVALID

            elif target != "GE" and transfer != 100:
                self.state = OtaState.INVALID

            else:
                self.state = OtaState.COMPLETED

        elif result == "0":

            if download is None or download < 100:

                self.state = OtaState.DOWNLOAD_FAILED

            elif download == 100 and (
                    transfer is None or transfer < 100
            ):

                self.state = OtaState.TRANSFER_FAILED

            else:

                self.state = OtaState.INVALID

        else:

            self.state = OtaState.INVALID

        return self.state

    def check_download_progress(self, percent):

        # 检查进度范围
        if not 0 <= percent <= 100:
            raise AssertionError(
                f"下载进度超出范围：{percent}%"
            )

        # 检查是否倒退
        if self.last_download_percent is not None:

            if percent < self.last_download_percent:
                raise AssertionError(
                    f"下载进度倒退："
                    f"{self.last_download_percent}% → {percent}%"
                )

        # 更新进度
        if percent != self.last_download_percent:
            self.download_history.append(percent)

            self.last_download_percent = percent

            return True

        return False

    def check_transfer_progress(self, percent):

        # 检查进度范围
        if not 0 <= percent <= 100:
            raise AssertionError(
                f"传输进度超出范围：{percent}%"
            )

        # 下载必须先完成
        if self.last_download_percent != 100:
            raise AssertionError(
                "固件下载尚未完成，不能进入蓝牙传输阶段"
            )

        # 检查是否倒退
        if self.last_transfer_percent is not None:

            if percent < self.last_transfer_percent:
                raise AssertionError(
                    f"传输进度倒退："
                    f"{self.last_transfer_percent}% → {percent}%"
                )

        # 更新进度
        if percent != self.last_transfer_percent:
            self.transfer_history.append(percent)

            self.last_transfer_percent = percent

            self.state = OtaState.TRANSFERRING

            return True

        return False

    def mark_timeout(self):

        if self.state not in (
                OtaState.COMPLETED,
                OtaState.DOWNLOAD_FAILED,
                OtaState.TRANSFER_FAILED,
                OtaState.INVALID
        ):
            self.state = OtaState.TIMEOUT

        return self.state


class OtaState(Enum):
    WAITING = "等待升级"

    DOWNLOADING = "固件下载中"

    TRANSFERRING = "蓝牙传输中"

    COMPLETED = "升级成功"

    DOWNLOAD_FAILED = "下载失败"

    TRANSFER_FAILED = "传输失败"

    TIMEOUT = "升级超时"

    INVALID = "异常状态"
