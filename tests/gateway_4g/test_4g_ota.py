import json
import queue
import time
import uuid

import pytest

from config_loader import load_yaml
from utils.gateway_4g.connect_client import ConnectClient
from utils.logger import logger
from utils.mqtt_client import get_topic_queue, subscribe_and_wait
from utils.mqtt_listener import clear_queue
from utils.ota import OtaMonitor, OtaParser, OtaState


CONFIG = load_yaml("gateway_4g/ota.yaml")
TARGETS = CONFIG["targets"]


class Test4GOta:
    @pytest.mark.skipif(TARGETS["GE"]["enabled"] is not True, reason="ota.yaml 中 GE 未启用")
    def test_ota_ge(self, mqtt_client, request):
        """2.04 手动升级 GE 网关。"""
        logger.info("开始 GE 网关升级用例，检查手动选择范围")
        self._run_ota(mqtt_client, request, "GE")
        logger.info("GE 网关升级及广播恢复校验完成")

    @pytest.mark.skipif(TARGETS["SM02"]["enabled"] is not True, reason="ota.yaml 中 SM02 未启用")
    def test_ota_sm02(self, mqtt_client, request):
        """2.05 手动升级 SM02 床垫。"""
        logger.info("开始 SM02 床垫升级用例，检查手动选择范围")
        self._run_ota(mqtt_client, request, "SM02")
        logger.info("SM02 床垫升级及逐台结果校验完成")

    @pytest.mark.skipif(TARGETS["SC02"]["enabled"] is not True, reason="ota.yaml 中 SC02 未启用")
    def test_ota_sc02(self, mqtt_client, request):
        """2.05 手动升级 SC02 标签。"""
        logger.info("开始 SC02 标签升级用例，检查手动选择范围")
        self._run_ota(mqtt_client, request, "SC02")
        logger.info("SC02 标签升级及逐台结果校验完成")

    def _run_ota(self, mqtt_client, request, target):
        """只允许单独选中一个 OTA 用例，防止运行整个文件时连续刷写。"""
        gateway = CONFIG["gateway"]
        settings = TARGETS[target]
        context = f"网关 {gateway['usbmac']}，目标 {target}"
        logger.info(f"开始 OTA 测试，{context}，结果超时 {settings['timeout']} 秒")
        selected = []
        for item in request.session.items:
            if isinstance(item, pytest.Function) and item.cls is Test4GOta:
                selected.append(item.name)
        logger.info(f"{context}，预期单独选择一个 OTA 用例，实际选择 {selected}")
        if len(selected) != 1:
            logger.warning(f"{context}，选中了多个 OTA 用例，跳过升级，未下发指令")
            pytest.skip("请单独运行一个 OTA 测试函数")
        try:
            usbmac = gateway["usbmac"]
            if target == "GE":
                payload = {
                    "taskId": str(uuid.uuid4()),
                    "usbmac": usbmac,
                    "target": target,
                    "url": settings["url"],
                    "version": settings["version"],
                    "allow_downgrade": settings["allow_downgrade"],
                }
                macs = [usbmac]
            else:
                payload = OtaParser.build_payload(gateway, dict(settings, target=target))
                macs = [item["mac"].replace(":", "").upper() for item in payload["device"]]
                logger.info(f"{context}，预期 1~5 台不同设备，实际 {macs}")
                assert 1 <= len(macs) <= 5 and len(set(macs)) == len(macs), macs
                for mac in macs:
                    assert len(mac) == 12 and all(c in "0123456789ABCDEF" for c in mac), mac

            context += f"，taskId={payload['taskId']}"
            topics = ["response_topic"]
            if target == "GE":
                topics.append("broadcast_topic")
            queues = {}
            for key in topics:
                topic = gateway[key].format(usbmac=usbmac)
                logger.info(f"{context}，订阅 {topic}，超时 10 秒")
                queues[key] = get_topic_queue(mqtt_client, topic)
                subscribed = subscribe_and_wait(mqtt_client, topic, timeout=10)
                assert subscribed, f"订阅失败 {topic}，实际 {subscribed!r}"
                clear_queue(queues[key])
                logger.info(f"{context}，已订阅 {topic}，清理后剩余 {queues[key].qsize()} 条")

            downlink = gateway["downlink_topic"].format(usbmac=usbmac)
            logger.info(f"{context}，准备向 {downlink} 下发 OTA，目标 MAC {macs}")
            sent = ConnectClient.publish_command(mqtt_client, downlink, payload)
            assert sent, f"{context}，OTA 发布失败"
            results = self.check_results(queues["response_topic"], payload, macs, settings["timeout"])
            if target == "GE":
                result, received_at = results[usbmac]
                self.check_broadcast(queues["broadcast_topic"], gateway, result, received_at)
            for mac, (result, _) in results.items():
                assert result == "1", f"{context}，{mac} 预期 result=1，实际 {result}"
        except Exception:
            logger.exception(f"OTA 测试失败，{context}")
            raise
        logger.info(f"OTA 测试通过，{context}，全部目标 result=1")

    @staticmethod
    def check_results(messages, payload, macs, timeout):
        """下载进度由整批设备共享，透传和结果按 MAC 分开断言。"""
        target = payload["target"]
        task = f"{target} taskId={payload['taskId']}"
        monitors = {mac: OtaMonitor(target) for mac in macs}
        results = {}
        deadline = time.monotonic() + timeout
        logger.info(f"{task}，等待 OTA/RSP，目标 {macs}，总超时 {timeout} 秒")
        while len(results) < len(macs):
            remaining = deadline - time.monotonic()
            pending = monitors.keys() - results.keys()
            if remaining <= 0:
                raise AssertionError(f"{task}，等待 {pending} 超时，已有结果 {results}")
            try:
                message = messages.get(timeout=min(10, remaining))
            except queue.Empty:
                logger.info(f"{task}，仍等待 {pending}，剩余 {max(0, deadline - time.monotonic()):.1f} 秒")
                continue

            data = json.loads(message["payload"])
            if not OtaParser.match_task(data, payload["taskId"]):
                continue
            assert data.get("usbmac", payload["usbmac"]) == payload["usbmac"], "OTA 网关不匹配"
            assert data.get("target", target) == target, f"预期 {target}，实际 {data.get('target')}"
            # 公共解析器接收百分比字符串，兼容固件直接返回整数。
            for field in ("downloadPercent", "transferPercent"):
                if type(data.get(field)) is int:
                    data[field] = str(data[field])
            report = OtaParser.parse(data)
            logger.info(f"收到 OTA 回执：{report}")
            kind = report["msg_type"]
            assert kind in ("progress", "result"), f"未知 msgType={kind}"
            download = OtaParser.parse_percent(report["download_percent"])
            transfer = OtaParser.parse_percent(report["transfer_percent"])

            if kind == "progress" and transfer is None:
                assert download is not None, f"{task}，缺少下载进度"
                for mac in pending:
                    monitors[mac].check_download_progress(download)
                logger.info(f"{task}，下载进度 {download}%，预期 0~100% 且不倒退")
                continue

            mac = payload["usbmac"]
            if target != "GE":
                if not report["mac"] and str(report["result"]) == "0":
                    raise AssertionError(f"{task}，整批升级失败，最后下载进度 {download}%")
                matches = [addr for addr in macs if OtaParser.match_device(data, addr)]
                assert matches, f"{task}，预期设备 {macs}，实际 {report['mac']}"
                mac = matches[0]
            assert mac not in results, f"{task}，{mac} 已收到最终结果，重复上报 {kind}"
            monitor = monitors[mac]
            if kind == "progress":
                assert target != "GE" and download == 100, f"{task}，透传前下载应为 100%，实际 {download}"
                monitor.check_transfer_progress(transfer)
                logger.info(f"{task}，{mac} 透传进度 {transfer}%，预期不倒退")
                continue

            result = str(report["result"])
            assert result in ("0", "1"), f"{task}，未知结果 {result}"
            state = monitor.update_result(dict(data, result=result, target=target))
            logger.info(f"{task}，{mac} 预期升级成功，实际 {state.value}，下载 {download}，透传 {transfer}")
            if result == "1":
                # GE 可能只在 result 中上报 100%，先校验并补记，已有相同进度由监视器去重。
                if target == "GE" and download is not None:
                    logger.info(f"{task}，网关 {mac}，成功回执预期下载 100%，实际 {download}%")
                    added = monitor.check_download_progress(download)
                    logger.info(f"{task}，是否新增进度：{added}，完整下载进度历史：{monitor.download_history}")
                history = monitor.download_history
                # 仅 SM02、SC02 允许首条下载进度非零，仍须收到下载进度且以 100% 结束。
                if target in ("SM02", "SC02"):
                    logger.info(f"{task}，{mac} 下载起点不限，预期终点 100%，实际下载进度 {history}")
                    assert history and history[-1] == 100, f"{task}，{mac} 下载进度缺失或未达到 100%，实际 {history}"
                else:
                    assert history and history[0] == 0 and history[-1] == 100, (
                        f"{task}，缺少完整下载进度，实际 {history}，请检查是否跳过同版或低版本升级"
                    )
                if target != "GE":
                    assert monitor.transfer_history, f"{task}，{mac} 未收到透传进度"
                assert state == OtaState.COMPLETED, f"{task}，{mac} 最终进度未达到 100%"
            else:
                logger.error(f"{task}，{mac} 升级失败，下载进度 {report['download_percent']}，透传进度 {report['transfer_percent']}")
                if target != "GE":
                    assert download is not None, f"{mac} 失败结果缺少下载进度"
                    monitor.check_download_progress(download)
                    if monitor.transfer_history or transfer is not None:
                        assert transfer is not None, f"{mac} 失败结果缺少透传进度"
                        monitor.check_transfer_progress(transfer)
            results[mac] = (result, message["received_at"])
        logger.info(f"{task}，收齐 {len(results)} 台设备的结果 {results}")
        return results

    @staticmethod
    def check_broadcast(messages, gateway, result, received_at):
        """检查结果后的有效广播，广播本身不能证明发生过重启。"""
        mac = gateway["usbmac"]
        since = received_at
        if result == "1":
            since += gateway["reboot_delay"]
        deadline = since + gateway["recovery_timeout"]
        logger.info(f"网关 {mac}，result={result}，等待 {since - received_at:.1f} 秒后的广播，超时 {gateway['recovery_timeout']} 秒")
        while time.monotonic() < deadline:
            try:
                message = messages.get(timeout=max(0, min(10, deadline - time.monotonic())))
            except queue.Empty:
                logger.info(f"网关 {mac}，仍等待有效广播，剩余 {max(0, deadline - time.monotonic()):.1f} 秒")
                continue
            if message["received_at"] < since:
                continue
            data = json.loads(message["payload"])
            devices = data.get("device")
            if data.get("usbmac") == mac and isinstance(devices, list) and devices:
                logger.info(f"网关 {mac}，结果后 {message['received_at'] - received_at:.2f} 秒收到广播，设备 {len(devices)} 台")
                return
        raise AssertionError(f"网关 {mac}，result={result} 后未收到有效广播")
