"""One answer to "does the internet work?" for the status bar, the banner and the verdict.

Without internet a first start read "All clear", "Offline" and "No internet connection
detected" on the same screen, and one lost ping to the last test address read "Offline".
"""
import pytest

from modules.internet_state import InternetCheck, InternetState, check_internet

NOTHING = InternetCheck(works=False, router_answers=True)
WORKS = InternetCheck(works=True)


def _down(check=NOTHING) -> InternetState:
    state = InternetState()
    state.on_check(check)
    state.on_check(check)
    return state


# ── When it is down ───────────────────────────────────────────────────────────

def test_nothing_is_claimed_before_the_first_check():
    state = InternetState()
    assert (state.now, state.trouble, state.in_doubt) == ("", None, False)


def test_one_failed_check_is_a_hiccup_and_is_asked_again():
    state = InternetState()
    state.on_check(WORKS)
    state.on_check(NOTHING)
    assert state.now == "up" and state.in_doubt and state.trouble is None
    state.on_check(NOTHING)
    assert state.now == "down" and not state.in_doubt


def test_a_lost_ping_to_one_test_address_changes_nothing():
    """The status bar followed whichever address was pinged last: google.com by default."""
    state = InternetState()
    assert not state.on_ping("8.8.8.8", "OK")
    assert not state.on_ping("google.com", "FAIL")
    assert state.now == "up"


def test_lost_pings_alone_never_say_down_but_ask_for_a_real_check():
    state = InternetState()
    for host in ("8.8.8.8", "1.1.1.1", "google.com") * 3:
        assert state.on_ping(host, "FAIL")
    assert state.now == ""


def test_any_answer_ends_the_outage_at_once():
    state = _down()
    state.on_ping("1.1.1.1", "OK")
    assert state.now == "up" and state.trouble is None
    state = _down()
    state.on_check(WORKS)
    assert state.now == "up"


def test_answers_from_before_the_outage_do_not_hide_it():
    state = InternetState()
    state.on_ping("8.8.8.8", "OK")
    state.on_check(NOTHING)
    state.on_check(NOTHING)
    assert state.now == "down"
    state.on_ping("google.com", "FAIL")
    assert state.now == "down"


def test_slow_only_when_every_address_that_answers_is_slow():
    state = InternetState()
    state.on_ping("8.8.8.8", "OK")
    state.on_ping("google.com", "SLOW")
    assert state.now == "up"
    state.on_ping("8.8.8.8", "SLOW")
    assert state.now == "slow"
    state.on_check(WORKS)
    assert state.now == "slow", "a port that opens says nothing about speed"


# ── What it says ──────────────────────────────────────────────────────────────

@pytest.mark.parametrize("check, what, todo", [
    (InternetCheck(False, True), "no internet connection", "Your router answers"),
    (InternetCheck(False, False), "no internet connection", "Your router does not answer"),
    (InternetCheck(False, None), "no internet connection", "What's Wrong?"),
    (InternetCheck(False, None, has_router=False), "not connected to a router", "Wi-Fi"),
])
def test_it_says_where_it_stops_and_what_to_do(check, what, todo):
    detail, sub = _down(check).trouble
    assert what in detail and todo in sub


# ── The thorough check ────────────────────────────────────────────────────────

@pytest.fixture
def network(monkeypatch):
    """Answers of the four probes; every one is silent unless a test says otherwise."""
    from modules import layer_watch_probes, network_logger, probe_reachability, utils_net
    answers = {"tcp": False, "ping": -1.0, "web": False, "router": ("192.168.1.1", True)}
    asked = []

    def probe(name, result):
        def fn(*_a, **_k):
            asked.append(name)
            return result()
        return fn

    monkeypatch.setattr(utils_net, "tcp_probe", probe("tcp", lambda: (answers["tcp"], 1.0, "")))
    monkeypatch.setattr(network_logger, "_ping_once", probe("ping", lambda: answers["ping"]))
    monkeypatch.setattr(layer_watch_probes, "_web_check", probe("web", lambda: answers["web"]))
    monkeypatch.setattr(probe_reachability, "router_answers",
                        probe("router", lambda: answers["router"]))
    return answers, asked


def test_a_working_connection_is_asked_one_question(network):
    answers, asked = network
    answers["tcp"] = True
    assert check_internet() == InternetCheck(works=True)
    assert asked == ["tcp"], "every 30 seconds, so it must stay cheap"


@pytest.mark.parametrize("proof", [{"ping": 12.0}, {"web": True}])
def test_blocked_reference_sites_are_not_an_outage(network, proof):
    network[0].update(proof)
    assert check_internet().works


def test_silence_from_all_of_them_is_and_says_what_the_router_does(network):
    answers, _asked = network
    assert check_internet() == InternetCheck(False, router_answers=True)
    answers["router"] = ("192.168.1.1", False)
    assert check_internet() == InternetCheck(False, router_answers=False)
    answers["router"] = ("", None)
    assert check_internet() == InternetCheck(False, router_answers=None, has_router=False)


@pytest.mark.parametrize("host, on_the_internet", [
    ("8.8.8.8", True), ("2606:4700:4700::1111", True), ("one.one.one.one", True),
    ("192.168.1.9", False), ("10.0.0.1", False), ("fe80::1", False),
    ("nas", False), ("nas.lan", False), ("printer.local", False), ("hub.home", False)])
def test_what_is_in_the_home_and_what_is_not(host, on_the_internet):
    from modules.internet_state import is_internet_host
    assert is_internet_host(host) is on_the_internet
