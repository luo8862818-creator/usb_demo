from dataclasses import dataclass, field
from datetime import datetime

from utils.logger import logger


@dataclass
class Result:
    number: int
    group: str
    title: str
    key: str = ""
    status: str = "SKIP"
    reason: str = "尚未执行"
    details: dict = field(default_factory=dict)

    def finish(self, status, reason):
        """逐项保留结果，业务异常留到分组结束再交给 pytest。"""
        logger.info(f"[{self.number:02}] {self.title}，记录结果，原状态 {self.status}")
        self.status = status
        self.reason = reason
        message = f"[{self.number:02}] {self.title} [{status}] {reason}，实测 {self.details}"
        if status in ("BUG", "FAIL"):
            logger.error(message)
        else:
            logger.info(message)


def build_rows(group):
    """使用固定编号，单独执行也能对照完整测试计划。"""
    logger.info(f"生成 {group} GATT 测试计划")
    rows = []
    if group == "SM02":
        rows.append(Result(1, group, "正确 UUID 基准采集"))
    for index, name in enumerate(("Service", "Write", "Notify")):
        key = name.lower() + "_uuid"
        number = 2 + index * 2 if group == "SM02" else 8 + index
        rows.append(Result(number, group, f"错误 {name} UUID", key))
        if group == "SM02":
            rows.append(Result(number + 1, group, f"恢复正确 {name} UUID"))
    if group == "SC02":
        rows.append(Result(11, group, "正确 UUID 升级"))
    logger.info(f"{group} 共计划 {len(rows)} 项")
    return rows


def log_report(start, groups, config):
    """在模块结束时一次性输出多行文本，统计仅使用本次采集的结果。"""
    logger.info(f"汇总 GATT 用例，分组 {list(groups)}，开始时间 {start}")
    end = datetime.now()
    options = config["report"]
    line = "=" * 68
    lines = [line, "3.5.2.13  GATT 读/写属性功能测试报告",
             f"开始 {start:%Y-%m-%d %H:%M:%S}    结束 {end:%Y-%m-%d %H:%M:%S}    耗时 {end-start}",
             f"异常监听 {config['waveform']['listen_seconds']} 秒    OTA 超时 {config['ota']['timeout']} 秒"]
    all_rows = []
    for group, rows in groups.items():
        all_rows.extend(rows)
        lines.extend([line, "SM02 原始数据透传" if group == "SM02" else "SC02 OTA 升级"])
        if group == "SC02":
            lines.append(f"任务间隔 {config['ota']['task_interval_seconds']} 秒，设备升级结果与 GATT 断言分别列出")
        for row in rows:
            if group == "SC02":
                # 跳过和超时均不推断为设备升级失败。
                actual = row.details.get("设备升级结果", "未确认")
                if row.status == "SKIP":
                    actual = "未执行"
                lines.append(f"[{row.number:02}] {row.title}  设备升级结果：{actual}  GATT 断言 [{row.status}]  {row.reason}")
            else:
                lines.append(f"[{row.number:02}] {row.title}  [{row.status}]  {row.reason}")
            if options["show_detail"]:
                for label, value in row.details.items():
                    if label == "设备升级结果":
                        continue
                    lines.append(f"    {label}：{value}")

    if options["show_summary"]:
        lines.extend([line, "项目       总数   PASS   BUG   FAIL   SKIP"])
        for label, rows in [*groups.items(), ("合计", all_rows)]:
            states = [row.status for row in rows]
            lines.append(f"{label:<8} {len(rows):4} {states.count('PASS'):6} {states.count('BUG'):5} "
                         f"{states.count('FAIL'):6} {states.count('SKIP'):6}")
        passed = sum(row.status == "PASS" for row in all_rows)
        lines.append(f"计划项通过率（含跳过项） {passed / len(all_rows):.2%}")

    bugs = [row for row in all_rows if row.status == "BUG"]
    failures = [row for row in all_rows if row.status == "FAIL"]
    skipped = [row for row in all_rows if row.status == "SKIP"]
    if options["show_bug_list"]:
        lines.extend([line, f"BUG 汇总（违反 UUID 对照预期，共 {len(bugs)} 项）"])
        for index, row in enumerate(bugs, 1):
            lines.append(f"BUG-{index:02} {row.group} {row.title}，{row.reason}")
            lines.append(f"    目标 {row.details.get('设备')}，{row.details.get('参数对照')}，"
                         f"正确配置对照 {row.details.get('对照结果', '未完成')}")
            lines.append(f"    请核查网关对 {row.key} 的使用及设备侧交互记录")
    verdict = "PASS"
    if bugs or failures:
        verdict = "FAIL"
    elif skipped:
        verdict = "SKIP" if len(skipped) == len(all_rows) else "部分执行"
    lines.extend([line, f"最终结果 [{verdict}]  BUG {len(bugs)} 项，FAIL {len(failures)} 项，"
                  f"SKIP {len(skipped)} 项", line])
    logger.info("\n" + "\n".join(lines))
