def calculate_intervals(timestamps):
    """
    计算相邻消息的时间间隔
    """

    if len(timestamps) < 2:
        return []

    intervals = []

    for i in range(1, len(timestamps)):
        interval = timestamps[i] - timestamps[i - 1]

        intervals.append(interval)

    return intervals


def get_statistics(intervals):
    if not intervals:
        return None

    return {
        "count": len(intervals),
        "average": sum(intervals) / len(intervals),
        "min": min(intervals),
        "max": max(intervals)
    }


def find_abnormal_intervals(intervals, max_interval):
    abnormal = []

    for index, interval in enumerate(intervals):

        if interval > max_interval:
            abnormal.append({
                "index": index + 1,
                "interval": interval
            })

    return abnormal
