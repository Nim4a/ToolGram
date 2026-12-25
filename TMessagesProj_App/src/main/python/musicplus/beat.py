"""Loudness / beat reading for the fullscreen glitter.

Uses Android's Visualizer on the player's audio session when Telegram already holds the microphone
permission (Android requires it for this API; nothing is recorded). Always live audio when available;
otherwise it falls back to pulsing with the sung words."""
import time

from .compat import jarray, jbyte, jclass
from .equalizer import _EqEngine
from .safe import tolerated


class Beat:
    def __init__(self, own):
        self.own = own
        self.vis = None
        self.sid = 0
        self.wait = 0
        self.eq = None
        self.buf = None
        self.hit = self.last = self.last_hit = 0.0
        self.prev, self.flux = None, []  # previous spectrum, recent onset strengths
        self.lo, self.hi = None, None  # recent loudness range of what is actually playing

    def live(self):
        return self.vis is not None

    def allowed(self):
        with tolerated():
            return int(self.own.act.checkSelfPermission("android.permission.RECORD_AUDIO")) == 0
        return False

    def _attach(self):
        """Re-checked about once a second: permission may be granted, or the audio session change."""
        if self.wait > 0:
            self.wait -= 1
            return
        self.wait = 30
        if not self.allowed():
            return
        sid = 0
        with tolerated():
            if self.eq is None:
                self.eq = _EqEngine(self.own.p)
                self.measure = jclass("android.media.audiofx.Visualizer$MeasurementPeakRms")()
            sid = self.eq._session_of(self.eq._player())
        if sid <= 0 or sid == self.sid:
            return
        self.release()
        with tolerated():
            Vis = jclass("android.media.audiofx.Visualizer")
            vis = Vis(sid)
            size = int(Vis.getCaptureSizeRange()[1])
            vis.setCaptureSize(size)
            with tolerated():
                vis.setScalingMode(0)  # full 8-bit range at any volume, so soft kicks survive (RMS is unaffected)
            vis.setMeasurementMode(1)
            vis.setEnabled(True)
            self.vis, self.sid = vis, sid
            self.buf = jarray(jbyte)(size)
            self.lo = self.hi = None
            self.prev, self.flux = None, []

    def _onset(self):
        """Spectral flux: how much new sound just arrived, mostly in the kick / bass bins, with some of the
        snare / percussion range for songs with little bass."""
        with tolerated():
            if int(self.vis.getFft(self.buf)) == 0:
                raw = bytes(self.buf)
                n = min(32, len(raw) // 2)
                sg = lambda v: v - 256 if v > 127 else v
                mag = [(sg(raw[2 * k]) ** 2 + sg(raw[2 * k + 1]) ** 2) ** 0.5 for k in range(1, n)]
                prev, self.prev = self.prev, mag
                if prev is None:
                    return 0.0
                rise = [max(0.0, x - y) for x, y in zip(mag, prev)]
                return sum(rise[:5]) + 0.25 * sum(rise[5:])
        return 0.0

    def read(self, word):
        """(energy 0..1, hit 0..1). Call about 20 times a second."""
        now = time.monotonic()
        dt, self.last = min(0.2, now - self.last), now
        if self.wait <= 0 or self.vis is None:
            self._attach()  # it counts its own calls down, about once a second
        else:
            self.wait -= 1
        db = None
        if self.vis is not None:
            with tolerated():
                if int(self.vis.getMeasurementPeakRms(self.measure)) == 0:
                    db = int(self.measure.mRms) / 100.0
        self.hit *= 0.5 ** (dt / 0.11)  # instant attack, quick fall
        if db is None:
            if word:
                self.hit = 0.8
            return 0.3, self.hit
        if db <= -80.0:  # silence
            return 0.0, self.hit
        # stretch the song's own recent range over 0..1, so the volume setting does not matter
        self.hi = db if self.hi is None else max(db, self.hi - 0.7 * dt)
        self.lo = db if self.lo is None else min(db, self.lo + 0.7 * dt)
        energy = max(0.0, min(1.0, (db - self.lo) / max(8.0, self.hi - self.lo)))
        flux = self._onset()
        if len(self.flux) >= 8:
            mean = sum(self.flux) / len(self.flux)
            dev = (sum((x - mean) ** 2 for x in self.flux) / len(self.flux)) ** 0.5
            thr = mean + 1.3 * dev
            # a beat stands out from the last second and a half of this song; never two within 0.2 s
            if flux > max(thr, 6.0) and now - self.last_hit > 0.2:
                self.last_hit = now
                self.hit = max(self.hit, min(1.0, 0.6 + 0.4 * (flux - thr) / max(thr, 6.0)))
        self.flux = (self.flux + [flux])[-45:]
        return energy, self.hit

    def release(self):
        vis, self.vis, self.sid = self.vis, None, 0
        if vis is not None:
            with tolerated():
                vis.setEnabled(False)
            with tolerated():
                vis.release()
