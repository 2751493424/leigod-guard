"""令牌续期的时间计算与 90 天上限（不建窗口、不联网）。"""

import sys
import time

sys.path.insert(0, "app")

import main as mainmod  # noqa: E402

OK = 0
FAIL = 0


def check(name, cond, extra=""):
    global OK, FAIL
    if cond:
        OK += 1
        print(f"  OK   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


class FakeCfg:
    """只实现 token_status 用到的那几个方法。"""

    def __init__(self, data):
        self.data = dict(data)

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value

    def save(self):
        pass

    def add_event(self, *_args):
        pass


def make_api(data):
    api = mainmod.Api.__new__(mainmod.Api)  # 绕过 __init__：不碰真实配置与窗口
    api.cfg = FakeCfg(data)
    api._renewing = False
    api._last_renew_attempt = 0.0
    api._limit_notified_day = ""
    api._probe_token = ""
    api._renew_quiet = False
    return api


def now_ms():
    return int(time.time() * 1000)


def main():
    day = 86400000
    print("== 剩余天数与到期判定 ==")

    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - 2 * day,
        "token_cycle_started_at": now_ms() - 2 * day,
        "token_renew_enabled": True,
    })
    st = api.token_status()
    check("签发 2 天：剩余约 5 天", abs(st["remain_days"] - 5) < 0.1, st["remain_days"])
    check("签发 2 天：不进入到期窗口", st["expiring"] is False)

    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - int(6.5 * day),
        "token_cycle_started_at": now_ms() - int(6.5 * day),
        "token_renew_enabled": True,
    })
    st = api.token_status()
    check("剩半天：进入到期窗口", st["expiring"] is True, st)
    check("剩半天：小时数约 12", 10 <= st["remain_hours"] <= 13, st["remain_hours"])
    check("剩半天：未过期", st["expired"] is False)

    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - 8 * day,
        "token_cycle_started_at": now_ms() - 8 * day,
    })
    st = api.token_status()
    check("签发 8 天：判定过期", st["expired"] is True)
    check("签发 8 天：剩余归零不出现负数", st["remain_days"] == 0.0, st["remain_days"])

    print("== 90 天上限 ==")
    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - day,
        "token_cycle_started_at": now_ms() - 89 * day,
    })
    check("累计 89 天：未到上限", api.token_status()["limit_reached"] is False)

    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - day,
        "token_cycle_started_at": now_ms() - 90 * day,
    })
    check("累计 90 天：到上限", api.token_status()["limit_reached"] is True)

    print("== 续期入口的边界 ==")
    api = make_api({"account_token": "", "token_issued_at": 0, "token_cycle_started_at": 0})
    try:
        api.renew_token(False)
        check("未配置令牌时拒绝续期", False)
    except ValueError as exc:
        check("未配置令牌时拒绝续期", "登录" in str(exc), exc)

    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - day,
        "token_cycle_started_at": now_ms() - 91 * day,
    })
    try:
        api.renew_token(False)
        check("到 90 天上限时拒绝自动续期", False)
    except ValueError as exc:
        check("到 90 天上限时拒绝自动续期", "90" in str(exc), exc)

    # 自动模式冷却：刚试过就不该再起线程
    api = make_api({
        "account_token": "x" * 64,
        "token_issued_at": now_ms() - 7 * day,
        "token_cycle_started_at": now_ms() - 7 * day,
    })
    api._last_renew_attempt = time.time() - 60
    r = api.renew_token(True)
    check("冷却期内自动续期被跳过", r.get("msg") == "刚试过，稍后再试", r)

    print("== 开关落配置 ==")
    api = make_api({"token_renew_enabled": True})
    api.set_token_renew(False)
    check("关闭后写入配置", api.cfg.data.get("token_renew_enabled") is False)
    api.set_token_renew(True)
    check("开启后写入配置", api.cfg.data.get("token_renew_enabled") is True)

    print(f"\n通过 {OK} 项，失败 {FAIL} 项")
    return 1 if FAIL else 0


if __name__ == "__main__":
    sys.exit(main())
