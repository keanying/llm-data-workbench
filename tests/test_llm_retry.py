"""AI 接口调用失败自动重试：连接被断开（WinError 10054）、读到一半断、超时、429 / 5xx 重试；4xx（Key / 权限 / 地址）不重试。"""
import http.client
import io
import json
import socket
import urllib.error

import pytest

from workbench.core import llm

CFG = dict(ai_api_key="k", ai_model="m", ai_base_url="https://x/api/v3", ai_timeout_s=5)
OK = json.dumps({"output_text": '{"ok":true}'})


@pytest.fixture
def seq(monkeypatch):
    """按顺序让 _post 抛错或返回；返回调用次数计数和等待时长。"""
    state = dict(calls=0, waits=[])
    monkeypatch.setattr(llm.time, "sleep", lambda s: state["waits"].append(s))

    def setup(*outcomes):
        it = iter(outcomes)

        def fake(url, key, body, timeout):
            state["calls"] += 1
            o = next(it)
            if isinstance(o, BaseException):
                raise o
            return o, "rid-1"
        monkeypatch.setattr(llm, "_post", fake)
        return state
    return setup


def http_err(code, body="{}", headers=None):
    return urllib.error.HTTPError("https://x", code, "err", headers or {}, io.BytesIO(body.encode()))


def test_connection_reset_then_ok(seq):
    st = seq(ConnectionResetError(10054, "远程主机强迫关闭了一个现有的连接。"), urllib.error.URLError(ConnectionResetError(10054, "x")), OK)
    out, _, meta = llm.call(CFG, "hi")
    assert out == '{"ok":true}' and st["calls"] == 3 and meta["retries"] == 2
    assert "自动重试 2 次后成功" in meta["note"] and st["waits"] == [2.0, 4.0]


def test_read_broken_and_timeout_and_5xx_are_retried(seq):
    st = seq(http.client.RemoteDisconnected("closed"), socket.timeout("t"), http_err(503), OK)
    llm.call(CFG, "hi")
    assert st["calls"] == 4


def test_gives_up_after_retries_with_clear_message(seq):
    st = seq(*[ConnectionResetError(10054, "远程主机强迫关闭了一个现有的连接。")] * (llm.RETRIES + 1))
    with pytest.raises(llm.AIError) as ei:
        llm.call(CFG, "hi")
    assert st["calls"] == llm.RETRIES + 1
    assert "连接被对方断开" in str(ei.value) and f"已自动重试 {llm.RETRIES} 次" in str(ei.value)


@pytest.mark.parametrize("code", [400, 401, 403, 404])
def test_client_errors_not_retried(seq, code):
    st = seq(http_err(code, json.dumps({"error": {"code": "Bad", "message": "no"}})), OK)
    with pytest.raises(llm.AIError) as ei:
        llm.call(CFG, "hi")
    assert st["calls"] == 1 and ei.value.http_status == code and "重试" not in str(ei.value)


def test_429_waits_longer_and_honors_retry_after(seq):
    st = seq(http_err(429), http_err(429, headers={"Retry-After": "9"}), OK)
    llm.call(CFG, "hi")
    assert st["waits"] == [4.0, 9.0]


def test_cfg_can_turn_retry_off(seq):
    st = seq(ConnectionResetError(10054, "x"), OK)
    with pytest.raises(llm.AIError):
        llm.call(dict(CFG, ai_retries=0), "hi")
    assert st["calls"] == 1


def test_deadline_stops_retrying(seq):
    st = seq(ConnectionResetError(10054, "x"), OK)
    with pytest.raises(llm.AIError):
        llm.call(dict(CFG, ai_deadline=llm.time.time() + 1), "hi")
    assert st["calls"] == 1


def test_budget_leaves_room_for_retries():
    assert llm.budget(dict(CFG, ai_timeout_s=60, ai_retries=3)) == 60 + 10 + 2 + 4 + 8
    assert llm.budget(dict(CFG, ai_timeout_s=60, ai_retries=5)) == 60 + 10 + 2 + 4 + 8 + 16 + 30
    assert llm.budget(dict(CFG, ai_timeout_s=60, ai_retries=0)) == 70


def test_retries_default_and_settable():
    assert llm.DEFAULTS["ai_retries"] == llm.RETRIES
    assert llm.config({"ai_retries": 8})["ai_retries"] == 8
    assert llm.config({"ai_retries": 0})["ai_retries"] == 0
