# Spike — warm UIA on the splash *before* `show()` (the remaining `0x8001010d` race)

**Status:** IMPLEMENTED (2026-12-13), approved by the owner after the PoC below. See "Result"
at the end.
**Follows:** [splash-uia-com-fault.md](splash-uia-com-fault.md) (RULE-WIN10), which root-caused
the fault and shipped the warmup. This spike closes the window that fix left open.

---

## One-line summary

The warmup runs *after* `_splash.show()` + `app.processEvents()`. A UIA client that is already
polling the desktop when NetSentinel starts sends its first `WM_GETOBJECT` the moment the splash
becomes visible, **inside `show()` itself**, so the one-time UIAutomationCore init still happens
in an input-synchronous call and still logs `0x8001010d`. Sending the warmup to the splash's
native window **before** `show()` removes that window: measured 6/6 launches faulted with today's
order, 0/6 with the warmup moved ahead of `show()`.

---

## 1. Windows API involved

Unchanged from RULE-WIN10: a same-thread `SendMessageW(hwnd, WM_GETOBJECT, 0, UIA_ROOT_OBJECT_ID)`
(`ui/uia_warmup.py`) makes Qt call `UiaReturnRawElementProvider` from a context where its first-use
`CoCreateInstance` is legal (`InSendMessage()` is false). Nothing new is called; only *when* it is
called changes.

What the original spike did not cover is the ordering inside startup:

```python
# app.py today (lines 1732-1742)
_splash = QSplashScreen(_splash_base, Qt.WindowType.WindowStaysOnTopHint)
if not _start_minimised:
    _splash.show()                               # <- window becomes visible; Qt pumps here
    app.processEvents()                          # <- and here
    warm_up_uia_provider(int(_splash.winId()))   # <- too late if a client is already polling
```

`show()` makes the window visible, which raises the `EVENT_OBJECT_SHOW` WinEvent. A client
walking the desktop then sends `WM_GETOBJECT` to the new top-level window. Qt dispatches that
sent message the next time the thread pumps, and `show()` pumps. So the client's call is the
first `WM_GETOBJECT` the process answers, and the warmup three lines later finds UIA already
initialised (the hard way).

The original spike measured "UIA client attached during startup → fault (once)" and fixed it, but
its end-to-end test (`tests/test_uia_warmup.py::test_real_app_logs_no_com_fault_when_a_uia_client_attaches`)
sleeps 5 s before the client attaches. By then the warmup has run, so the test cannot see this
race. The chaos harness can: it starts polling at launch.

### Evidence from the live app (R4, 2026-12-13)

| Launch | UIA driver | `netsentinel_crash.log` |
|---|---|---|
| 1 | scanning the desktop from launch | 6,785,419 → 6,785,627 (**+208 bytes**), `0x8001010d` at `app.py:1734` (`_splash.show()`) |
| 2 | first scan 25 s after launch (splash gone) | 6,785,627 → 6,785,627 (**+0**) |

The fault line is `_splash.show()`, i.e. before the warmup ran, not inside it.

---

## 2. PyInstaller frozen exe

No new incompatibility. The warmup uses `ctypes.WinDLL("user32")`, which the frozen build
already loads for the current call site, and no module, DLL or data file is added. The
change moves one existing call three lines earlier in `main()`. The frozen build follows the
same `main()` path as `python app.py`, so the PoC result carries over. It still has to be
confirmed on an installed build during the owner's chaos run.

---

## 3. PyQt6 constraints

- **`_splash.winId()` before `show()`** forces the splash's native window into existence while
  it is still hidden (`QWidget::create()`). It is the splash, not the Dashboard: RULE-WIN12's
  "nothing may force `winId()` before `showMaximized()`" applies to the main window, whose
  geometry Qt would later re-push. The splash has fixed geometry and is shown immediately
  afterwards.
- **Qt serves a provider for a hidden window.** `QWindowsUiaAccessibility::handleWmGetObject`
  resolves the window's accessible root whether or not it is visible: the PoC's pre-show
  warmup returned a non-zero `LRESULT` (`True`) every time, in 6.3–7.1 ms.
- **No client can reach the hidden window first.** Between `winId()` and the warmup there is no
  event pumping, and a hidden window is not in the UIA desktop tree, so no cross-process
  `WM_GETOBJECT` can be dispatched to it before the warmup.
- **Tray-only start (RULE-STARTUP1 outcome 3):** unchanged. The call stays inside
  `if not _start_minimised:`, so a tray-only launch still never creates the splash's native
  window, never shows it, and never forces `winId()`. The second, idempotent call site after
  `window.show()` still covers that mode exactly as before.
- **Accessibility must still work (RULE-WIN10, "validate by reading the tree").** In every PoC
  trial the client read the window's title after the pre-show warmup.

---

## 4. Proof of concept

Throwaway scripts, not in the repo:

- `uia_prewarm_poc.py`: a bare PyQt6 app mirroring `app.py`'s splash sequence (800×500
  `QSplashScreen`, `WindowStaysOnTopHint`, `setPixmap` + `processEvents` for 4 s like
  `_splash_msg()`, then a `QMainWindow`, then `splash.close()`). It uses the real
  `ui/uia_warmup.py` and has `faulthandler` writing to a per-launch log. Mode `after` is
  today's order; mode `before` warms on `int(splash.winId())` before `show()`.
- `uia_race_driver.py`: a pywinauto UIA client that enumerates
  `Desktop(backend="uia").windows()` and reads each title in a tight loop, **started 0.5 s
  before each launch** (as the chaos harness does), then counts `8001010d` in that launch's
  log.

Result, 6 launches per mode, alternating:

| Order | Launches that logged `0x8001010d` | Fault location | Client read our title |
|---|---|---|---|
| today: `show()` → `processEvents()` → warmup | **6 / 6** | line of `splash.show()` | yes |
| proposed: `winId()` → warmup → `show()` | **0 / 6** | — | yes |

**Verdict: works.** The deterministic part (a provider is returned before `show()`) and the
race part (no fault with a client polling from launch) both hold.

---

## The change

```python
_splash = QSplashScreen(_splash_base, Qt.WindowType.WindowStaysOnTopHint)
if not _start_minimised:
    # RULE-WIN10: warm BEFORE show(). A UIA client already polling the desktop sends
    # its first WM_GETOBJECT as soon as the splash is visible, and show() pumps that
    # message, so a warmup after show() is too late (docs/spikes/splash-uia-warmup-before-show.md).
    warm_up_uia_provider(int(_splash.winId()))
    _splash.show()
    app.processEvents()
```

Tests, written first (RULE-T3), RED against today's `app.py`:

1. `tests/test_uia_warmup.py::test_app_py_warms_the_splash_before_showing_it`: an AST order
   guard inside `main()`, asserting the `warm_up_uia_provider(...)` call on `_splash` comes
   before `_splash.show()`. It runs in the normal suite, so it is what keeps the order.
2. The existing monkey/slow end-to-end test starts its UIA polling before `Popen` instead of
   after a 5 s sleep, so it reproduces this race instead of missing it. It is local-only
   (`monkey` marker) and is not part of the commit gate.

Unchanged: `ui/uia_warmup.py`, the second call site after `window.show()`, the tray-only path,
RULE-WIN12 ordering for the main window. The old spike's "immediately after `_splash.show()`"
snippet gets a one-line pointer to this document.

Acceptance (RULE-REQ1):
1. Test 1 is RED before the change and GREEN after it; the whole of `tests/test_uia_warmup.py` stays green.
2. `debug_launch` logs `window.show() called OK`.
3. Verified in live app: with a UIA client polling from launch, `netsentinel_crash.log` gains
   0 bytes over 3 launches, and the client reads the Dashboard title.

---

## Result (2026-12-13)

- **RED, both tests, before the change:** the order guard failed with `assert 1742 < 1734`. The
  end-to-end test, now polling from launch, logged `0x8001010d` at `app.py:1734`
  (`_splash.show()`) on two runs in a row.
- **The end-to-end test had a second, older defect.** It matched the window to `Popen.pid`, but a
  venv's `python.exe` on Windows is a launcher that runs the real interpreter as a child, so the
  window's PID never matched and the test failed with "no UIA window within 90s" before it
  reached the crash-log check. It now accepts the launched PID and its descendants (psutil). Two
  pywinauto clients polling at once was ruled out as a cause first: stopping the background
  poller before the lookup made no difference.
- **GREEN:** `tests/test_uia_warmup.py` 7 passed, and the monkey end-to-end test passed. The
  startup-order tests (`test_startup_show_sequence`, `test_tray_icon_always_shown`,
  `test_app_settings`, `test_startup_repaint_guard`) also pass: 25 passed in total.
- **Live, real profile:** 3 launches of `app.py` with a UIA client polling the desktop from
  0.5 s before each launch. `netsentinel_crash.log` went 6,785,627 → 6,785,627 (+0) on all three,
  and the client read the Dashboard title ("NetSentinel") about 7.2 s after each launch.