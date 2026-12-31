"""What a person does on the page, in short names, and how it is recorded."""
import base64
import json
import re
import time
from datetime import timedelta
from pathlib import Path

from playwright.sync_api import expect
from script import SCRIPT

OUTPUT = Path(__file__).resolve().parents[2] / "reports" / "e2e"  # ignored by Git
PASSWORD = "made-up password"


class Recorder:
    """One browser window. Takes screenshots and is silent; VoicedRecorder makes the videos with voice."""

    def __init__(self, page, name, mails, clock):
        self.page, self.name, self.mails, self.clock, self.count = page, name, mails, clock, 0

    def start(self):
        """The first page is there."""

    def say(self, line):
        """Speak this line of script.py. Only in the videos with voice."""

    def look(self, text):
        """Scroll to this text, so that the viewer can see it. Only in the videos with voice."""

    def finish(self):
        self.page.wait_for_timeout(800)

    def days_later(self, days):
        """Jump over some days, for the app and for the browser."""
        self.clock.ahead += timedelta(days=days)
        self.page.clock.set_fixed_time(self.clock.now())

    def shot(self, what):
        """Take a screenshot of the whole page. The pauses make the video easy to follow."""
        self.count += 1
        self.page.wait_for_timeout(700)
        folder = OUTPUT / "screenshots"
        # A question darkens only the visible part, so then only that part is taken.
        asked = self.page.locator("dialog[open]").count() > 0
        self.page.screenshot(path=folder / f"{self.name}_{self.count:02}_{what}.png", full_page=not asked)
        self.page.wait_for_timeout(700)

    def _point_at(self, target):
        """Before something is used. Here only for the subclass."""

    def _type(self, box, text):
        box.press_sequentially(text, delay=35)

    def _field(self, label):
        field = self.page.get_by_label(label, exact=True)
        self._point_at(field)
        return field

    def _press(self, inside, text):
        button = self.page.locator(inside).get_by_role("button", name=text, exact=True)
        self._point_at(button)
        button.click()

    def write(self, label, text):
        box = self._field(label)
        box.fill("")
        self._type(box, str(text))

    def set_date(self, label, day):
        self._field(label).fill(day)

    def pick(self, label, option):
        self._field(label).select_option(label=option)

    def tick(self, label):
        self._field(label).check()

    def click(self, text):
        self._press("main", text)

    def menu(self, text):
        self._press("nav", text)

    def confirm(self, text):
        self._press("dialog", text)

    def sees(self, text):
        expect(self.page.get_by_text(text).first).to_be_visible(timeout=10_000)

    def log_in(self, name, password=PASSWORD):
        self.write("Email or customer ID", name)
        self.write("Password", password)
        self.click("Log in")
        self.page.get_by_role("button", name="Log out").wait_for()

    def log_out(self):
        self._press("header", "Log out")
        self.sees("You are logged out.")

    def code(self, to):
        """The code in the newest email. Real customers read it in their mailbox."""
        for _ in range(100):  # the app may answer the page before it sends the email
            if self.mails and self.mails[-1][0] == to:
                break
            self.page.wait_for_timeout(100)
        assert self.mails[-1][0] == to, "The email did not come"
        return re.search(r"code is (\S+)\. ", self.mails[-1][2]).group(1)


# A mouse pointer, because the recording has none. A ring shows a click. It is a "popover", so that it
# can also lie above the question boxes.
POINTER = """
addEventListener("DOMContentLoaded", () => {
  const space = "http://www.w3.org/2000/svg";
  const box = document.createElement("div"), svg = document.createElementNS(space, "svg");
  const arrow = document.createElementNS(space, "path"), ring = document.createElement("div");
  box.popover = "manual";
  box.setAttribute("aria-hidden", "true");
  Object.assign(box.style, { position: "fixed", inset: "auto", left: "0", top: "0", margin: "0", padding: "0",
    border: "0", background: "none", overflow: "visible", pointerEvents: "none", width: "0", height: "0" });
  Object.assign(ring.style, { position: "absolute", left: "-18px", top: "-18px", width: "36px", height: "36px",
    borderRadius: "50%", background: "rgb(200 162 74 / .55)", opacity: "0" });
  svg.setAttribute("viewBox", "0 0 24 24");
  Object.assign(svg.style, { position: "absolute", left: "-4px", top: "-2px", width: "28px", height: "28px" });
  arrow.setAttribute("d", "M4 2v17l4.5-4 3 6.5 3-1.4-3-6.3H18z");
  Object.assign(arrow.style, { fill: "#111", stroke: "#fff", strokeWidth: "1.5" });
  svg.append(arrow);
  box.append(ring, svg);
  document.documentElement.append(box);
  const [x, y] = (sessionStorage.getItem("pointer") ?? "640,500").split(",");
  const move = (left, top) => { box.style.left = left + "px"; box.style.top = top + "px"; };
  move(x, y);
  box.showPopover();
  addEventListener("mousemove", (event) => {
    move(event.clientX, event.clientY);
    sessionStorage.setItem("pointer", `${event.clientX},${event.clientY}`);
  }, true);
  addEventListener("mousedown", () => ring.animate(
    [{ opacity: 1, transform: "scale(.4)" }, { opacity: 0, transform: "scale(1.3)" }], 450), true);
  const front = () => { box.hidePopover(); box.showPopover(); };
  new MutationObserver(front).observe(document.getElementById("confirm"), { attributeFilter: ["open"] });
});
"""


class VoicedRecorder(Recorder):
    """Does every step while its line is spoken, and starts no line before the last one has ended.

    The voice itself is not played: its length is known (narrate.py), and the moments are written down.
    """

    BETWEEN_LINES = 0.55  # seconds
    AFTER_THE_LAST = 1.8

    def __init__(self, *args):
        super().__init__(*args)
        lengths = json.loads((OUTPUT / "voice" / "lengths.json").read_text(encoding="utf-8"))
        self.lengths = {line: length["seconds"] for line, length in lengths[self.name].items()}
        self.folder = OUTPUT / "recorded" / self.name
        self.folder.mkdir(parents=True, exist_ok=True)
        for old in self.folder.glob("*.jpg"):
            old.unlink()
        self.pictures, self.lines, self.voice_ends = [], [], 0.0

    def start(self):
        self.began = time.time()
        self.voice_ends = self.began + 0.6
        self.browser_link = self.page.context.new_cdp_session(self.page)
        self.browser_link.on("Page.screencastFrame", self._keep_picture)
        self.browser_link.send("Page.startScreencast", {"format": "jpeg", "quality": 93, "everyNthFrame": 1})
        self.page.wait_for_timeout(300)

    def _keep_picture(self, frame):
        name = f"{len(self.pictures):05}.jpg"
        (self.folder / name).write_bytes(base64.b64decode(frame["data"]))
        self.pictures.append({"file": name, "at": max(0.0, frame["metadata"]["timestamp"] - self.began)})
        self.browser_link.send("Page.screencastFrameAck", {"sessionId": frame["sessionId"]})

    def _wait(self, seconds):
        if seconds > 0:
            self.page.wait_for_timeout(seconds * 1000)

    def say(self, line):
        assert line in SCRIPT[self.name], line
        self._wait(self.voice_ends + self.BETWEEN_LINES - time.time())
        now = time.time()
        self.lines.append({"name": line, "start": now - self.began})
        self.voice_ends = now + self.lengths[line]
        self._wait(0.35)  # first the word, then the hand

    def finish(self):
        self._wait(self.voice_ends + self.AFTER_THE_LAST - time.time())
        end = time.time() - self.began
        self.browser_link.send("Page.stopScreencast")
        self.page.wait_for_timeout(200)
        times = {"end": end, "lines": self.lines, "pictures": [p for p in self.pictures if p["at"] < end]}
        (self.folder / "times.json").write_text(json.dumps(times), encoding="utf-8")

    def shot(self, what):
        self._wait(0.6)

    def confirm(self, text):
        self._wait(self.voice_ends - time.time())  # the question stays open while it is explained
        super().confirm(text)

    def look(self, text):
        self._scroll_to(self.page.get_by_text(text).first)

    def _scroll_to(self, target):
        moved = target.evaluate("""(it) => {
            const { top, bottom } = it.getBoundingClientRect();
            if (it.closest("dialog, header, nav") || (top > 110 && bottom < innerHeight - 90)) return false;
            const before = scrollY, end = document.documentElement.scrollHeight - innerHeight;
            const to = Math.max(0, Math.min(end, before + (top + bottom - innerHeight) / 2));
            scrollTo({ top: to, behavior: "smooth" });
            return Math.abs(to - before) > 1;
        }""")
        if moved:
            self._wait(0.7)

    def _point_at(self, target):
        target.wait_for()
        self._scroll_to(target)
        box = target.bounding_box()
        x, y = box["x"] + min(box["width"] / 2, 160), box["y"] + box["height"] / 2
        from_x, from_y = self.page.evaluate("(sessionStorage.getItem('pointer') ?? '640,500').split(',').map(Number)")
        steps = 18
        for step in range(1, steps + 1):
            part = step / steps
            part = part * part * (3 - 2 * part)  # slow, fast, slow
            self.page.mouse.move(from_x + (x - from_x) * part, from_y + (y - from_y) * part)
            self._wait(0.016)
        self._wait(0.15)

    def _type(self, box, text):
        box.press_sequentially(text, delay=max(30, min(75, 1300 / len(text))))
        self._wait(0.2)
