def assert_equal(actual, expected, message=""):

    assert actual == expected, (
        message or
        f"实际结果：{actual}，预期结果：{expected}"
    )


def assert_true(value, message="断言失败"):

    assert value, message


def assert_not_none(value, message="数据不能为空"):

    assert value is not None, message


def assert_in_range(value, min_value, max_value, message=""):

    assert min_value <= value <= max_value, (
        message or
        f"{value} 不在范围 [{min_value}, {max_value}] 内"
    )


def assert_list_not_empty(data, message="列表不能为空"):

    assert isinstance(data, list) and data, message