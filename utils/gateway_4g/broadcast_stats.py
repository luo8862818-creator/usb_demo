import queue
import statistics
import time
from dataclasses import dataclass, field

from utils.logger import logger


def collect_packets(messages, start, end):
    """按回调时间取包。到期后继续取出已入队的窗口内消息。"""
    logger.info(f"开始收集广播，窗口 {end - start:.2f} 秒")
    packets = []
    previous_time = None
    while True:
        remaining = max(0, end - time.monotonic())
        try:
            message = messages.get(timeout=remaining)
        except queue.Empty:
            break

        received_at = message["received_at"]
        if received_at > end:
            break
        if received_at >= start:
            packets.append(message)
            packet_number = len(packets)
            if previous_time is None:
                logger.info("收到第 1 包广播数据，开始计算相邻包间隔")
            else:
                interval = received_at - previous_time
                logger.info(
                    f"收到第 {packet_number} 包广播数据，"
                    f"距上一包 {interval:.6f}s（{interval * 1000:.3f}ms）"
                )
            previous_time = received_at

    logger.info(f"广播收集结束，共 {len(packets)} 包")
    return packets


@dataclass
class BroadcastReport:
    packet_count: int
    intervals: list = field(default_factory=list)
    anomalies: list = field(default_factory=list)
    runs: list = field(default_factory=list)
    errors: list = field(default_factory=list)
    fast: int = 0
    normal: int = 0
    slow: int = 0
    severe: int = 0
    longest_run: int = 0
    longest_silence: float = 0
    mean: float = 0
    deviation: float = 0
    abnormal_ratio: float = 0
    severe_ratio: float = 0


def analyze_broadcast(timestamps, start, end, timing):
    """仅统计客户端接收间隔。异常序号取相邻两包中后一包的编号。"""
    report = BroadcastReport(len(timestamps))
    lower = timing["min_interval"]
    upper = timing["max_interval"]
    severe_limit = timing["max_single_interval"]
    run_length = 0

    for index in range(1, len(timestamps)):
        packet_number = index + 1
        # 消除浮点减法在 0.95、1.05、1.20 等边界上的微小误差。
        gap = round(timestamps[index] - timestamps[index - 1], 9)
        report.intervals.append(gap)

        if lower <= gap <= upper:
            report.normal += 1
            run_length = 0
            continue

        if gap < lower:
            report.fast += 1
            kind = "偏快"
        else:
            report.slow += 1
            kind = "偏慢"

        if gap > severe_limit:
            report.severe += 1
            kind = "严重超时"

        report.anomalies.append((packet_number, gap, kind))
        run_length += 1
        report.longest_run = max(report.longest_run, run_length)
        if run_length == 2:
            report.runs.append((packet_number - 1, packet_number))
        elif run_length > 2:
            report.runs[-1] = (packet_number - run_length + 1, packet_number)

    # 首尾等待只参与断流检查，不计入相邻间隔的均值和分布。
    if timestamps:
        first_wait = timestamps[0] - start
        last_wait = end - timestamps[-1]
        longest_gap = max(report.intervals, default=0)
        report.longest_silence = max(first_wait, last_wait, longest_gap)
    else:
        report.longest_silence = end - start

    # 以下默认阈值集中在 broadcast.yaml，需按产品验收标准调整。
    minimum = max(2, timing["min_packets"])
    if report.packet_count < minimum:
        report.errors.append(f"数据不足，收到 {report.packet_count} 包，至少需要 {minimum} 包")

    if report.longest_silence > timing["max_silence"]:
        report.errors.append(f"最长静默 {seconds(report.longest_silence)} 超过允许值")

    count = len(report.intervals)
    if count == 0:
        return report

    report.mean = statistics.mean(report.intervals)
    report.deviation = statistics.pstdev(report.intervals)
    report.abnormal_ratio = len(report.anomalies) / count
    report.severe_ratio = report.severe / count

    if not lower <= report.mean <= upper:
        report.errors.append(f"平均间隔 {seconds(report.mean)} 超出正常范围")
    if report.severe_ratio > timing["max_severe_ratio"]:
        report.errors.append(f"严重异常比例 {report.severe_ratio:.2%} 超限")
    if report.longest_run > timing["max_consecutive"]:
        report.errors.append(f"连续异常 {report.longest_run} 次超限")

    return report


def seconds(value):
    return f"{value:.6f}s（{value * 1000:.3f}ms）"


def log_report(report, timing):
    for number, gap, kind in report.anomalies:
        logger.warning(f"第 {number - 1} → {number} 包：{seconds(gap)}，{kind}")
    for first, last in report.runs:
        logger.warning(f"第 {first}～{last} 包连续异常，共 {last - first + 1} 次")

    lower = timing["min_interval"]
    upper = timing["max_interval"]
    lines = [
        "=" * 50,
        "4G 网关广播上报间隔统计（MQTT 客户端接收时间）",
        f"目标上报间隔：{seconds(timing['target_interval'])}",
        f"允许正常范围：{seconds(lower)} ～ {seconds(upper)}",
        f"监听时长：{seconds(timing['listen_duration'])}",
        f"总接收包数：{report.packet_count}，最低要求：{timing['min_packets']}",
        f"有效间隔数：{len(report.intervals)}",
        f"最长静默：{seconds(report.longest_silence)}，上限：{seconds(timing['max_silence'])}",
    ]
    if report.intervals:
        lines.extend([
            f"平均间隔：{seconds(report.mean)}",
            f"最小间隔：{seconds(min(report.intervals))}",
            f"最大间隔：{seconds(max(report.intervals))}",
            f"总体标准差：{seconds(report.deviation)}",
            "间隔分布：",
            f"小于 {lower * 1000:g}ms：{report.fast} 次",
            f"{lower * 1000:g}～{upper * 1000:g}ms：{report.normal} 次",
            f"大于 {upper * 1000:g}ms：{report.slow} 次",
            f"严重异常（超过 {seconds(timing['max_single_interval'])}）：{report.severe} 次",
            f"严重异常比例：{report.severe_ratio:.2%}，上限：{timing['max_severe_ratio']:.2%}",
            f"最长连续异常次数：{report.longest_run}，上限：{timing['max_consecutive']}",
            f"异常比例：{report.abnormal_ratio:.2%}",
        ])
    else:
        lines.append("无相邻数据包，无法计算间隔统计和比例")

    conclusion = "通过"
    if report.errors:
        conclusion = "失败，" + "；".join(report.errors)
    lines.append(f"测试结论：{conclusion}")
    lines.append("=" * 50)
    # 逐行记录统计结果，让每一行都带有时间、线程和代码位置。
    for line in lines:
        logger.info(line)
