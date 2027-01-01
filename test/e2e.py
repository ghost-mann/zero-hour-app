#!/usr/bin/env python3
"""Drives the real app on an emulator and checks what data actually gets out.
e2e.py --apk zero-hour.apk --probes DIR [--old previous.apk] [--shots DIR] [--quick]
Erases Zero Hour's data on the emulator it runs against, and refuses to run on a real phone."""
import argparse, base64, http.server, json, os, re, socket, subprocess, sys, threading, time, traceback

ap = argparse.ArgumentParser()
for a in ('--apk', '--probes'): ap.add_argument(a, required=True)
ap.add_argument('--old'); ap.add_argument('--shots', default='shots'); ap.add_argument('--only', help='comma-separated tests, after installing'); ap.add_argument('--quick', action='store_true', help='skip the reboot and the long outage')
o = ap.parse_args(); os.makedirs(o.shots, exist_ok=True)
APP, A, B = 'com.ghostmann.zerohour', 'com.ghostmann.probe.a', 'com.ghostmann.probe.b'
LOOK = 'com.ghostmann.probe.look'

# ---- a server on this computer that the probes try to reach
class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.end_headers()
        try:
            if self.path != '/stream': return self.wfile.write(b'hello')
            for i in range(400): self.wfile.write(b'line %d\n' % i); self.wfile.flush(); time.sleep(.25)
        except OSError: pass
web = http.server.ThreadingHTTPServer(('0.0.0.0', 0), H); web.daemon_threads = True; PORT = web.server_port
threading.Thread(target=web.serve_forever, daemon=True).start()
udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); udp.bind(('0.0.0.0', PORT))
def echo():
    while True: d, who = udp.recvfrom(256); udp.sendto(d, who)
threading.Thread(target=echo, daemon=True).start()

# ---- talking to the phone
def adb(*a, t=60, ok=False, raw=False):
    try: r = subprocess.run(['adb', *a], capture_output=True, timeout=t)
    except subprocess.TimeoutExpired:
        if ok: return b'' if raw else ''
        raise
    if r.returncode and not ok: raise RuntimeError(f"adb {' '.join(a)}: {(r.stdout + r.stderr).decode(errors='replace')[-400:]}")
    return r.stdout if raw else r.stdout.decode(errors='replace').replace('\r', '')
def sh(c, **k): return adb('shell', c, **k)
def until(f, t=20, gap=.5):
    end = time.time() + t
    while True:
        v = f()
        if v or time.time() > end: return v
        time.sleep(gap)
class Node:
    def __init__(s, n): s.text, s.desc, s.id, *s.box = n
    def tap(s): x, y, X, Y = s.box; sh(f'input tap {(x + X) // 2} {(y + Y) // 2}')
def screen():
    m = re.search(r'tree=(\S+)', sh('am instrument -w com.ghostmann.probe.look/probe.Look', ok=True, t=30))
    return [Node(n) for n in json.loads(base64.b64decode(m.group(1)))] if m else []
def see(p, t=25):
    """The first thing on screen whose text or label matches p."""
    return until(lambda: next((n for n in screen() if re.search(p, n.text) or re.search(p, n.desc) or re.search(p, n.id)), None), t)
def tap(p, t=25):
    n = see(p, t)
    if not n: raise AssertionError(f'"{p}" is not on screen. There is: {[n.text or n.desc for n in screen() if n.text or n.desc][:25]}')
    n.tap(); return n
def press(p, then, t=25):
    """Taps p until `then` shows. A busy phone can drop a tap; p is only tapped again if it is still there."""
    for i in range(4):
        if (n := see(p, t if i == 0 else 2)): n.tap()
        if see(then, 10): return
    raise AssertionError(f'tapped "{p}" but "{then}" never came. There is: {[n.text or n.desc for n in screen() if n.text or n.desc][:25]}')
def shot(n): open(f'{o.shots}/{API}-{n}.png', 'wb').write(adb('exec-out', 'screencap', '-p', raw=True, ok=True))
def home(): sh(f'am start -n {APP}/.MainActivity'); time.sleep(1.5)
def log(tag='ZHPROBE'): return sh(f'logcat -d -v raw -s {tag}:I', ok=True)
turn = 0
def probe(pkg, stream=False):
    global turn; turn += 1; id = f'n{os.getpid()}x{turn}'
    sh(f'am force-stop {pkg}'); sh(f'am start -n {pkg}/probe.Probe --es id {id} --ei port {PORT}' + (' --ez stream true' if stream else ''))
    if stream: return id
    m = until(lambda: re.search(re.escape(f'{pkg} {id}') + r' (.*) end', log()), 25)
    return m.group(1) if m else 'no answer from the probe'
ON, OFF = 'tcp=ok udp=ok dns=ok', 'tcp=no udp=no dns=no'
def resolves(): return 'PING example.com (' in sh('ping -c1 -W1 example.com', ok=True, t=15)
def expect(pkg, want, tries=1):
    """Blocking has to hold the first time (tries=1). Getting back online may take the phone a moment."""
    for i in range(tries):
        got = probe(pkg)
        if got == want: return
        if want == ON and got == 'tcp=ok udp=ok dns=no' and not resolves():
            # The shell is never blocked. If it can't look up a name either, the phone's own internet is down.
            print('  the phone itself has no internet, waiting for it', flush=True); assert until(resolves, 90, 3), 'the phone lost its internet'
            if (got := probe(pkg)) == want: return
        time.sleep(1)
    raise AssertionError(f'{pkg[-1].upper()}: expected {want}, got {got}')
def dark():
    # Android 8 to 11 write "ni{[type: VPN[], state: CONNECTED/", later ones "ni{VPN CONNECTED". No other VPN is installed here.
    return bool(re.search(r'ni\{(VPN CONNECTED|\[type: VPN\[[^\]]*\], state: CONNECTED)', sh('dumpsys connectivity', ok=True)))
def pick(name):
    home(); tap('Find an app')
    if not see('^Probe$', 1): sh('input text Probe'); time.sleep(1)
    time.sleep(1.5) # the list slides up for the keyboard; a tap on the way would miss
    was = tap(rf'^{name}, ').desc
    for i in range(2):
        if until(lambda: (n := see(rf'^{name}, ', 2)) and n.desc != was, 4): break
        # The keyboard's own first-use tips can lie over the apps. Closing it takes them away.
        if 'mInputShown=true' in sh('dumpsys input_method'): sh('input keyevent 4'); time.sleep(1)
        tap(rf'^{name}, ')
    else: assert see(rf'^{name}, ').desc != was, f'tapping {name} did nothing'
    # Choosing closes the keyboard since 1.3.0. In older versions it stays, over the switch. Back closes it, but would leave the app if it were gone.
    if 'mInputShown=true' in sh('dumpsys input_method'): sh('input keyevent 4'); time.sleep(1)
def go():
    home(); press(r'^Go dark( again| now)?$', r'^Continue$|permission_allow_button|^android:id/button1$|\d+ apps? dark|Every app is dark')
    def step():
        for n in screen():
            if n.text == 'Continue' or n.id.endswith('permission_allow_button') or n.id == 'android:id/button1': n.tap(); time.sleep(1); return
        return dark()
    assert until(step, 60), 'never went dark'
    assert see(r'\d+ apps? dark|Every app is dark'), 'the screen does not say dark'
def back(): home(); press('^Come back online$', '^Everything is online$'); assert until(lambda: not dark()), 'the VPN is still up'
def clock():
    n = until(lambda: next((n for n in screen() if re.fullmatch(r'(\d+ d )?\d+:\d\d:\d\d', n.text)), None), 25); assert n, 'no timer on screen'
    p = [int(x) for x in re.findall(r'\d+', n.text)]; return p[-3] * 3600 + p[-2] * 60 + p[-1]
def crash():
    sh(f'am crash $(pidof -s {APP})', ok=True)
    # Android 8 keeps a crashed app frozen behind a "has stopped" box until somebody closes it.
    # In the background, so that what follows still happens straight after the crash.
    if int(API) < 28: threading.Timer(1, lambda: sh('am broadcast -a android.intent.action.CLOSE_SYSTEM_DIALOGS', ok=True)).start()
def times():
    """Opens History and reads how many stretches it holds."""
    home(); press('^Time dark$', '^Today$|Go dark once')
    sh('input swipe 300 1200 300 300 300'); time.sleep(1); l = [n.text for n in screen()]; shot('history'); sh('input keyevent 4'); time.sleep(1)
    return int(l[l.index('Times you went dark') + 1]) if 'Times you went dark' in l else 0
def boot():
    adb('wait-for-device', t=240); assert until(lambda: sh('getprop sys.boot_completed', ok=True).strip() == '1', 240, 2), 'never booted'
    until(lambda: 'package:' in sh('pm path android', ok=True), 60)

# ---- the tests, in the order a person would meet these situations
def installs():
    for p in (APP, A, B, LOOK): adb('uninstall', p, ok=True)
    for f in (f'{o.probes}/probe-look.apk', f'{o.probes}/probe-a.apk', f'{o.probes}/probe-b.apk', o.old or o.apk): adb('install', f, t=180)
    sh('logcat -G 16M', ok=True); sh(f'cmd statusbar add-tile {APP}/.DarkTile'); home(); press('^Choose apps$', '^Everything is online$', 90)
def online_first(): expect(A, ON, 5); expect(B, ON, 3)
def blocks_the_chosen(): pick('Probe A'); go(); expect(A, OFF)
def leaves_the_rest(): expect(B, ON)
def returns_without_the_keyboard():
    """After a search, coming back from another app must show the big switch, not the keyboard over it."""
    home(); tap('Find an app')
    if not see('^Probe$', 1): sh('input text Probe')
    time.sleep(2); n = see('^Probe B, '); tall = int(re.findall(r'x(\d+)', sh('wm size'))[-1])
    # Only Android 8 had this, and most newer emulators show just a thin strip instead of a keyboard, so nothing needs to move there.
    assert n and (int(API) > 27 or n.box[3] < tall * .65), f'the results stay behind the keyboard: Probe B is at {n and n.box}'
    def away_and_back():
        pick('Probe B'); time.sleep(1); sh(f'am start -n {A}/probe.Probe'); time.sleep(2); home(); time.sleep(2)
        return 'mInputShown=true' in sh('dumpsys input_method')
    came = [away_and_back() for i in range(2)] # twice, so Probe B ends up as it was
    assert not any(came), 'the keyboard came back and hides the switch'
def survives_update():
    adb('install', '-r', o.apk, t=180)
    # Android stops the app to replace it, so apps are online for about a second. That is why the app won't update itself while dark.
    time.sleep(5); assert until(dark, 40), 'not dark after the update'; expect(A, OFF); expect(B, ON)
    home(); assert see('^1 app dark$')
def timer_runs():
    home(); a, t = clock(), time.time(); time.sleep(5); b = clock(); gone = time.time() - t; shot('dark')
    assert abs((b - a) - gone) < 4, f'{b - a} s on the timer in {gone:.0f} s'
def changes_while_dark():
    pick('Probe B'); time.sleep(2); expect(B, OFF); expect(A, OFF); pick('Probe B'); time.sleep(2); expect(B, ON, 3); expect(A, OFF)
def survives_being_killed():
    home(); a = clock()
    for i in range(3):
        crash(); expect(A, OFF) # straight away: nothing may slip out while the app restarts
    expect(B, ON); assert until(lambda: sh(f'pidof {APP}', ok=True).strip(), 20), 'the app did not come back by itself'
    home(); b = clock(); assert a <= b < a + 150, f'timer went from {a} to {b}'
def comes_back(): back(); expect(A, ON, 5); expect(B, ON, 3); n = times(); assert n == 1, f'history holds {n} stretches, not 1'
def press_tile():
    w = int(re.findall(r'(\d+)x\d+', sh('wm size'))[-1])
    for i in range(3): # the panel may open on a later page, and a busy phone can drop a swipe
        sh('cmd statusbar expand-settings'); time.sleep(2)
        for j in range(4):
            if see('^Zero Hour', 2): tap('^Zero Hour'); shot('tile'); return
            sh(f'input swipe {w // 5} 700 {w * 4 // 5} 700 350'); time.sleep(1.5)
        sh('cmd statusbar collapse'); time.sleep(2)
    raise AssertionError('the Zero Hour switch is not in the panel')
def shut_panel(): sh('cmd statusbar collapse'); time.sleep(1)
def lets_go_at_once():
    """Nothing is trying to connect, so no packet comes along to end the blocker's wait."""
    sh(f'am force-stop {A}'); home(); n = see('^Go dark$'); assert n, 'no switch on screen'; switch = f'input tap {(n.box[0] + n.box[2]) // 2} {(n.box[1] + n.box[3]) // 2}'
    for wait in (1.6, 2.2, 2.8, 3.4):
        sh(switch); assert until(dark, 15, .1), 'never went dark'; time.sleep(wait) # the switch ignores taps while the screen is changing
        sh(switch); t = time.time(); assert until(lambda: not dark(), 20, .1), 'still cut off 20 s after coming back online'
        gone = time.time() - t; assert gone < 2, f'still cut off {gone:.0f} s after coming back online'; time.sleep(2)
    assert see('^Everything is online$')
def cuts_a_running_download():
    id = probe(A, stream=True); lines = lambda: len(re.findall(re.escape(f'{A} {id}') + ' line', log()))
    assert until(lambda: lines() > 4, 20), 'the download never started'
    press_tile(); assert until(dark, 20), 'the switch did not go dark'
    time.sleep(1.5); a = lines(); time.sleep(4); b = lines(); assert a == b, f'{b - a} more lines arrived after going dark'; shut_panel()
def tile():
    home(); assert see(r'^1 app dark$'), 'the app does not know the switch went dark'
    press_tile(); assert until(lambda: not dark(), 20), 'the switch did not come back'; shut_panel(); assert see('^Everything is online$')
def frantic_taps():
    n = see('^Go dark$'); x, y = (n.box[0] + n.box[2]) // 2, (n.box[1] + n.box[3]) // 2
    for i in range(3): sh(f'for i in 1 2 3 4 5 6 7; do input tap {x} {y}; done'); time.sleep(4); n = see(r'^\d+ apps? dark$|^Everything is online$'); assert n, 'lost the main screen'; assert ('dark' in n.text) == dark(), 'screen and phone disagree'
def fits_a_small_phone():
    if dark(): back()
    try:
        sh('settings put system time_12_24 24; wm size 720x1280; wm density 320; settings put system font_scale 1.3'); time.sleep(3); home()
        for word in ('History', 'Settings', 'Go dark', 'Choose all'):
            n = see(f'^{word}$'); assert n, f'{word} is missing'; assert 0 <= n.box[0] < n.box[2] <= 720 and n.box[3] <= 1280 and n.box[3] - n.box[1] > 20, f'{word} is cut off: {n.box}'
        shot('small'); press('^Schedules. ', '^Sleep, 22'); press('^Sleep, 22', '^New schedule$'); shot('small-schedule'); n = see('^Save schedule$'); assert n and n.box[3] <= 1280 and n.box[3] - n.box[1] > 20, 'Save schedule is out of reach'
        press('^Back$', '^Sleep, 22'); press('^Done$', '^Go dark$'); go(); shot('small-dark'); press('^Settings$', '^Colour$'); shot('small-settings'); sh('input keyevent 4'); time.sleep(1); back()
    finally: sh('wm size reset; wm density reset; settings put system font_scale 1.0'); time.sleep(3)
def monkey():
    sh(f'monkey -p {APP} --pct-syskeys 0 --pct-appswitch 5 --throttle 15 -s 42 1500', t=200, ok=True); sh('settings put system accelerometer_rotation 0; settings put system user_rotation 0'); sh('cmd statusbar collapse; input keyevent 4; input keyevent 3'); time.sleep(2) # it can leave a system panel open
    # Swiping down from the top, it can also reach the phone's own switches.
    if sh('settings get global airplane_mode_on').strip() == '1': sh('cmd connectivity airplane-mode disable'); print('  it had turned on airplane mode', flush=True)
    sh('svc wifi enable; svc data enable', ok=True); assert until(resolves, 60, 2), 'the phone has no internet after the random taps'
def fresh():
    sh(f'pm clear {APP}'); home(); press('^Choose apps$', '^Everything is online$', 60); pick('Probe A'); go(); expect(A, OFF)
# ---- groups, schedules and breaks
def clock_now(): h, m, s = map(int, sh('date +%H:%M:%S').split(':')); return h * 60 + m, s
def set_time(which, minute):
    """Types a time into the phone's own clock dialog."""
    minute %= 1440; press(rf'^{which} at .*, change$', 'android:id/toggle_mode$'); press('android:id/toggle_mode$', 'android:id/input_hour$')
    for part, n in (('hour', minute // 60), ('minute', minute % 60)):
        tap(f'android:id/input_{part}$'); sh('input keyevent 123 67 67 67'); sh(f'input text {n}'); time.sleep(.5)
    tap('^android:id/button1$'); assert see(f'^{which} at {minute // 60:02}:{minute % 60:02}, change$', 10), f'the dialog did not set {minute}'
def scroll_to(p):
    for i in range(6):
        if (n := see(p, 2)) and n.box[3] - n.box[1] > 20: return n
        w, h = map(int, re.findall(r'(\d+)x(\d+)', sh('wm size'))[-1]); sh(f'input swipe {w // 2} {h * 6 // 10} {w // 2} {h * 4 // 10} 300'); time.sleep(1)
    raise AssertionError(f'{p} is nowhere on this sheet')
def groups():
    fresh_start(); pick('Probe A'); home(); sh('input keyevent 4'); home()
    press('^Save as a group$', '^New group$'); press('^Save 1 app$', '^My group, group of 1 app$')
    shot('group'); press('^My group, group', '^Tap the apps you want to cut off'); press('^My group, group', '^1 app will lose WiFi')
    press('^Edit groups$', '^Edit My group'); press('^Edit My group', '^Edit group$'); press('^Delete this group$', '^Delete My group'); press('^Delete$', '^My group deleted$')
    press('^Undo$', '^Edit My group'); press('^Edit My group', '^Edit group$'); press('^Search apps$', '^Search apps$'); sh('input text Probe'); time.sleep(1)
    tap('^Probe B$'); assert see('^Save 2 apps$'), 'the second app was not added'; shot('group-edit')
    sh('input keyevent 4'); time.sleep(1.5) # the first closes the keyboard
    if not see('^Save your changes', 1): sh('input keyevent 4')
    assert see('^Save your changes'), 'leaving threw the changes away without asking'; press('^Discard$', '^Edit My group, 1 app$'); press('^Done$', '^Everything is online$')
    press('^My group, group', '^Tap the apps you want to cut off') # nothing ticked by hand from here on
def fresh_start():
    sh(f'pm clear {APP}'); sh('settings put system time_12_24 24'); home(); press('^Choose apps$', '^Everything is online$', 60)
def allow():
    def step():
        for n in screen():
            if n.id.endswith('permission_allow_button') or n.id == 'android:id/button1': n.tap(); time.sleep(1); return
        return see('^Schedules$', 1)
    press('^Continue$', r'permission_allow_button|^android:id/button1$|^Schedules$'); assert until(step, 40), 'never got back to the schedules'
def schedule_starts_a_killed_app():
    sh(f'appops set {APP} SCHEDULE_EXACT_ALARM allow', ok=True); time.sleep(1); home()
    press('^Schedules. Go dark on a schedule', '^Sleep, 22:00 to 06:00$'); press('^Sleep, 22', '^New schedule$'); shot('schedule-edit')
    m, s = clock_now(); start = m + (2 if s < 25 else 3); set_time('Goes dark', start); set_time('Comes back', start + 30)
    press('^Save schedule$', '^Android will ask about a VPN$'); allow(); shot('schedules'); assert not dark(), 'went dark before its time'
    press('^Done$', '^Schedules. Sleep starts today at'); shot('scheduled'); expect(A, ON, 3)
    # Gone from memory, as after a night of not being used: only the alarm is left to start it. (A force-stop would cancel that too.)
    sh('input keyevent 3'); time.sleep(3); sh(f'am kill --user 0 {APP}'); time.sleep(2); assert not sh(f'pidof {APP}', ok=True).strip(), 'the app is still in memory'
    assert until(dark, 200, 2), 'the schedule never started'; late = (clock_now()[0] - start) % 1440 * 60 + clock_now()[1]; print(f'  started {late} s after its time', flush=True); assert late < 60, f'{late} s late'
    expect(A, OFF); expect(B, ON); home(); assert see('^Schedules. Sleep ends at'), 'the screen does not say when it ends'; shot('schedule-on')
def taps_during_a_schedule_are_temporary():
    pick('Probe B'); time.sleep(2); expect(B, OFF); expect(A, OFF); pick('Probe B'); time.sleep(2); expect(B, ON, 3); expect(A, OFF); home(); sh('input keyevent 4'); home()
def takes_a_break():
    home(); press('^Settings$', '^Colour$'); scroll_to('^Shorter break$')
    for want in (3, 2, 1): press('^Shorter break$', f'^{want} min$')
    shot('break-length'); sh('input keyevent 4'); time.sleep(1); press('^Take a 1 min break$', '^On a break$'); t = time.time(); time.sleep(1); shot('break')
    assert until(lambda: not dark(), 5), 'still blocking in a break'; expect(A, ON, 4)
    crash(); assert until(dark, 100, 1), 'the break never ended'; gone = time.time() - t; assert 45 < gone < 90, f'a 1 min break took {gone:.0f} s'; expect(A, OFF)
    home(); press('^Take a 1 min break$', '^On a break$'); press('^1 more min$', '^On a break$'); assert (c := clock()) > 60, f'the break did not get longer: {c}'
    press('^Go dark$|^Go dark now$', '^1 app dark$'); assert until(dark, 10); expect(A, OFF)
def coming_back_skips_only_this_run():
    back(); expect(A, ON, 4); home(); assert see('^Schedules. Sleep is skipped until'), 'does not say it is skipped'; shot('skipped')
    crash(); time.sleep(4); home(); time.sleep(3); assert not dark(), 'a restart forgot that it was skipped'
    press('^Schedules. ', '^Resume Sleep$'); press('^Resume Sleep$', '^Running until'); assert until(dark, 10); expect(A, OFF); home()
def schedule_ends_by_itself():
    press('^Edit Sleep', '^Edit schedule$'); m, s = clock_now(); set_time('Comes back', m + (2 if s < 25 else 3)); press('^Save schedule$', '^Running until'); assert until(dark, 5); expect(A, OFF); home()
    press('^Done$', '^1 app dark$'); assert until(lambda: not dark(), 200, 2), 'the schedule never ended'; expect(A, ON, 4); home(); assert see('^Everything is online$'); assert see('^Tap the apps you want to cut off'), 'the schedule changed the hand-ticked apps'
def set_zone(z):
    for su in ('', 'su 0 '): # Android 8 only lets root change it
        sh(f'{su}service call alarm 3 s16 {z}', ok=True)
        if until(lambda: sh('getprop persist.sys.timezone').strip() == z, 3): return
    raise AssertionError(f'could not set the time zone to {z}')
def follows_the_clock():
    """A new time zone moves the schedule at once. Uses a zone 12 hours away, where it is the middle of the night if it was the middle of the day."""
    home(); press('^Schedules. ', '^Edit Sleep'); press('^Edit Sleep', '^Edit schedule$'); m, _ = clock_now(); set_time('Goes dark', m + 11 * 60); set_time('Comes back', m + 13 * 60); press('^Save schedule$', '^Schedules$'); press('^Done$', '^Everything is online$')
    z = sh('getprop persist.sys.timezone').strip(); off = sh('date +%z').strip(); h = int(off[:3]) + 12; h = h if h <= 14 else h - 24
    try:
        set_zone(f'Etc/GMT{-h:+d}'); assert until(dark, 15), 'did not notice the new time zone'; expect(A, OFF)
    finally: set_zone(z)
    assert until(lambda: not dark(), 15), 'did not notice the old time zone was back'
def survives_a_reboot():
    home(); clock(); time.sleep(62)
    # The way the power menu does it. `adb reboot` is more like pulling the battery: Android 14 can then forget the VPN permission
    # if it was only just given, because it saves it late. The app says so with a notification when that happens.
    def up():
        x = sh('cat /proc/uptime', ok=True, t=10).split()
        if not x: adb('reconnect', 'offline', ok=True, t=10) # the connection can stay stuck after the phone is back
        return float(x[0]) if x else float('inf')
    was = up(); sh('svc power reboot', ok=True, t=30)
    if not until(lambda: up() < was, 180, 3):
        print('  a normal restart did nothing here, cutting it short instead', flush=True)
        was = up(); adb('reboot', ok=True); assert until(lambda: up() < was, 180, 3), 'the phone never restarted'
    boot()
    sh('logcat -G 16M', ok=True); assert until(dark, 120, 2), 'not dark after a reboot'; time.sleep(3); expect(A, OFF)
    sh('input keyevent 82'); home(); assert see('^1 app dark$', 60); assert clock() > 60, 'the timer started over'
def outage_is_not_counted():
    # Disabled, because Android may bring back an app that was only stopped, and then there is no outage.
    sh(f'pm disable-user --user 0 {APP}'); time.sleep(3); assert not dark(), 'could not stop the app'; time.sleep(162)
    sh(f'pm enable {APP}'); time.sleep(2); home(); assert until(dark, 30), 'did not go dark again'
    c = clock(); assert c < 60, f'time when nothing was blocked was counted: the timer says {c} s'; n = times(); assert n == 2, f'history holds {n} stretches, not 2'
def no_crashes():
    c = sh('logcat -d -b crash', ok=True); bad = [b for b in c.split('FATAL EXCEPTION')[1:] if APP in b and 'shell-induced crash' not in b]
    bad += [l for l in re.findall(r'crashed while dark\n.*', sh('logcat -d -v raw -s ZeroHour:E', ok=True)) if 'shell-induced' not in l]
    assert not bad, bad[0][:900]; assert f'ANR in {APP}' not in sh('logcat -d -s ActivityManager:E', ok=True), 'the app froze'

boot(); assert adb('shell', 'getprop ro.kernel.qemu').strip() == '1' or 'emulator' in adb('get-serialno'), 'only runs on an emulator'
if float(sh('cat /proc/uptime').split()[0]) < 240: time.sleep(40) # a phone that has just booted is still busy
API = sh('getprop ro.build.version.sdk').strip(); print(f'Android {sh("getprop ro.build.version.release").strip()} (API {API})')
sh('wm size reset; wm density reset; settings put system font_scale 1.0', ok=True)
sh('for s in window_animation_scale transition_animation_scale animator_duration_scale; do settings put global $s 0; done; settings put global hide_error_dialogs 1; settings put secure show_ime_with_hard_keyboard 0; svc power stayon true; input keyevent 82', ok=True); sh('logcat -c; logcat -b crash -c', ok=True)
plan = [installs, online_first, blocks_the_chosen, leaves_the_rest] + ([survives_update] if o.old else []) + [returns_without_the_keyboard, timer_runs, changes_while_dark, survives_being_killed, comes_back, lets_go_at_once, cuts_a_running_download, tile, frantic_taps, fits_a_small_phone, monkey, groups, schedule_starts_a_killed_app, taps_during_a_schedule_are_temporary, takes_a_break, coming_back_skips_only_this_run, schedule_ends_by_itself, follows_the_clock, fresh]
plan += [] if o.quick else [survives_a_reboot, outage_is_not_counted]
if o.only: o.old = None; plan = [installs, online_first, blocks_the_chosen, comes_back] + [globals()[n] for n in o.only.split(',')]
failed = []
for f in plan + [no_crashes]:
    t = time.time()
    try: f(); r = 'pass'
    except Exception as e:
        r = f'FAIL  {e}'; failed.append(f.__name__); shot('fail-' + f.__name__)
        if not isinstance(e, AssertionError): traceback.print_exc()
        open(f'{o.shots}/{API}-fail-{f.__name__}.txt', 'w').write(sh(f'date; cat /proc/uptime; logcat -d; dumpsys notification --noredact | grep -A25 {APP}', ok=True))
    print(f'{f.__name__.replace("_", " "):26}{time.time() - t:5.0f} s  {r}', flush=True)
    if failed and f in (installs, online_first): break
print(f'{len(failed)} failed: {", ".join(failed)}' if failed else 'All passed'); sys.exit(bool(failed))
