import hashlib
import json
import math
import os
import secrets
import struct
import threading
import time
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, Line, RoundedRectangle
from kivy.metrics import dp
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.gridlayout import GridLayout
from kivy.uix.label import Label
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import platform

Window.clearcolor = (0.04, 0.05, 0.07, 1)


class CardBox(BoxLayout):
    def __init__(self, bg_color=(0.10, 0.12, 0.16, 1), radius=dp(12), **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(*bg_color)
            self.rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[radius])
        self.bind(pos=self._update, size=self._update)

    def _update(self, *args):
        self.rect.pos = self.pos
        self.rect.size = self.size


class HistoryCell(Label):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(0.09, 0.11, 0.15, 1)
            self.bg = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(6)])
            Color(0.20, 0.24, 0.31, 1)
            self.border = Line(
                rounded_rectangle=(self.x, self.y, self.width, self.height, dp(6)),
                width=1,
            )
        self.bind(pos=self._update, size=self._update)

    def _update(self, *args):
        self.bg.pos = self.pos
        self.bg.size = self.size
        self.border.rounded_rectangle = (self.x, self.y, self.width, self.height, dp(6))


class ManualNumberInput(TextInput):
    def on_focus(self, instance, value):
        if value:
            Clock.schedule_once(self._move_cursor_end, 0.05)

    def _move_cursor_end(self, dt):
        self.cursor = (len(self.text), 0)


# ================================================================
# KRİPTOGRAFİK VE İSTATİSTİKSEL MOTOR (NIST SP 800-90B + SHAKE-256)
# ================================================================

def time_jitter_packet() -> bytes:
    mask = (1 << 64) - 1
    return b"".join([
        struct.pack(">Q", time.time_ns() & mask),
        struct.pack(">Q", time.perf_counter_ns() & mask),
        struct.pack(">Q", threading.get_ident() & mask),
        struct.pack(">Q", os.getpid() & mask),
    ])


def von_neumann_whiten(raw: bytes) -> bytes:
    """Ardışık bit çiftlerinden sensör sapmasını (bias) temizler."""
    out = bytearray()
    acc = 0
    bit_count = 0
    for byte in raw:
        for shift in range(0, 8, 2):
            b1 = (byte >> shift) & 1
            b2 = (byte >> (shift + 1)) & 1
            if b1 != b2:
                acc = (acc << 1) | b1
                bit_count += 1
                if bit_count == 8:
                    out.append(acc)
                    acc = 0
                    bit_count = 0
    return bytes(out)


def nist_health_and_score(data: bytes) -> tuple[bool, int]:
    """
    NIST SP 800-90B Repetition Count & Adaptive Proportion kontrolleri
    ve 0-100 arası Shannon entropi kalite skoru döndürür.
    """
    n = len(data)
    if n < 32:
        return False, 0

    max_run = 1
    cur_run = 1
    freq = [0] * 256
    freq[data[0]] = 1
    transitions = 0

    for i in range(1, n):
        b = data[i]
        freq[b] += 1
        if b == data[i - 1]:
            cur_run += 1
            if cur_run > max_run:
                max_run = cur_run
        else:
            cur_run = 1
            transitions += 1

    if max_run >= 64:
        return False, 0

    if max(freq) > max(12, n * 0.25):
        return False, 10

    entropy = sum(-(c / n) * math.log2(c / n) for c in freq if c > 0)
    ent_norm = min(entropy / 8.0, 1.0)
    unique_ratio = min(sum(1 for c in freq if c > 0) / min(256, n), 1.0)
    trans_ratio = transitions / max(1, n - 1)
    score = round(ent_norm * 55 + unique_ratio * 25 + trans_ratio * 20)
    return True, max(0, min(100, score))


class HybridEntropyPool:
    """512 Baytlık sürekli beslenen SHAKE-256 entropi havuzu."""

    def __init__(self, size: int = 512):
        self.size = size
        self.pool = bytearray(os.urandom(size))
        self.counter = 0
        self.lock = threading.Lock()
        self.mix(os.urandom(256) + time_jitter_packet())

    def load_seed(self, hex_seed: str):
        if hex_seed and len(hex_seed) == self.size * 2:
            try:
                self.mix(bytes.fromhex(hex_seed))
            except Exception:
                pass

    def export_seed(self) -> str:
        with self.lock:
            h = hashlib.shake_256(b"EXPORT-SEED\x00" + self.pool + time_jitter_packet())
            return h.hexdigest(self.size)

    def mix(self, entropy_bytes: bytes):
        with self.lock:
            self.counter += 1
            s = hashlib.shake_256()
            s.update(b"HYBRID-TRNG-MIX\x00")
            s.update(self.pool)
            s.update(struct.pack(">Q", self.counter))
            s.update(struct.pack(">Q", len(entropy_bytes)))
            s.update(entropy_bytes)
            s.update(os.urandom(64))
            s.update(time_jitter_packet())
            self.pool[:] = s.digest(self.size)

    def extract(self, num_bytes: int) -> bytes:
        with self.lock:
            self.counter += 1
            s = hashlib.shake_256()
            s.update(b"HYBRID-TRNG-OUT\x00")
            s.update(self.pool)
            s.update(struct.pack(">Q", self.counter))
            s.update(os.urandom(64))
            s.update(time_jitter_packet())
            digest = s.digest(self.size + num_bytes)
            self.pool[:] = digest[:self.size]
            return digest[self.size:]

    def uniform_int(self, low: int, high: int) -> int:
        """Rejection Sampling ile sıfır modulo sapmalı tam sayı üretir."""
        if low == high:
            return low
        span = high - low + 1
        bits = (span - 1).bit_length()
        nbytes = (bits + 7) // 8
        mask = (1 << bits) - 1
        for _ in range(10000):
            candidate = int.from_bytes(self.extract(nbytes), "big") & mask
            if candidate < span:
                return low + candidate
        return low + (int.from_bytes(self.extract(32), "big") % span)


# ================================================================
# ÇOKLU DONANIM SENSÖR TOPLAYICI (KAMERA + MİKROFON + HAREKET)
# ================================================================

class MultiSensorCollector:
    def __init__(self):
        self._last_mic_digest = None

    def _collect_microphone(self) -> tuple[bytes, bool]:
        """Android AudioRecord ile ortam/devre gürültüsü + Von Neumann."""
        if platform != "android":
            return os.urandom(256), True
        try:
            from jnius import autoclass
            AudioRecord = autoclass("android.media.AudioRecord")
            AudioFormat = autoclass("android.media.AudioFormat")
            AudioSource = autoclass("android.media.MediaRecorder$AudioSource")

            rate = 16000
            ch = AudioFormat.CHANNEL_IN_MONO
            enc = AudioFormat.ENCODING_PCM_16BIT
            min_buf = AudioRecord.getMinBufferSize(rate, ch, enc)
            if min_buf <= 0:
                return b"", False

            buf_size = max(min_buf, 2048)
            rec = AudioRecord(AudioSource.MIC, rate, ch, enc, buf_size * 2)
            if rec.getState() != AudioRecord.STATE_INITIALIZED:
                rec.release()
                return b"", False

            rec.startRecording()
            pcm = bytearray()
            temp = bytearray(buf_size)
            deadline = time.monotonic() + 0.35
            try:
                while time.monotonic() < deadline and len(pcm) < 16384:
                    n = rec.read(temp, 0, len(temp))
                    if n > 0:
                        pcm.extend(temp[:n])
                    else:
                        time.sleep(0.005)
            finally:
                try:
                    rec.stop()
                except Exception:
                    pass
                rec.release()

            if len(pcm) < 256:
                return b"", False

            lsb_bytes = bytes(pcm[0::2])
            diffs = bytes((lsb_bytes[i] - lsb_bytes[i - 1]) & 0xFF for i in range(1, len(lsb_bytes)))
            whitened = von_neumann_whiten(diffs)
            if len(whitened) < 32:
                return b"", False

            digest = hashlib.blake2b(whitened, digest_size=32).digest()
            if self._last_mic_digest and secrets.compare_digest(digest, self._last_mic_digest):
                return b"", False
            self._last_mic_digest = digest
            return whitened + digest, True
        except Exception:
            return b"", False

    def _collect_motion_sensors(self) -> tuple[bytes, bool]:
        """İvmeölçer + Jiroskop + Manyetometre mikro-titreşim gürültüsü."""
        if platform != "android":
            return os.urandom(128), True
        try:
            from jnius import PythonJavaClass, autoclass, java_method
            PythonActivity = autoclass("org.kivy.android.PythonActivity")
            Context = autoclass("android.content.Context")
            Sensor = autoclass("android.hardware.Sensor")
            SensorManager = autoclass("android.hardware.SensorManager")

            activity = PythonActivity.mActivity
            sm = activity.getSystemService(Context.SENSOR_SERVICE)
            if sm is None:
                return b"", False

            samples = bytearray()
            lock = threading.Lock()

            class MotionListener(PythonJavaClass):
                __javainterfaces__ = ["android/hardware/SensorEventListener"]
                __javacontext__ = "app"

                @java_method("(Landroid/hardware/SensorEvent;)V")
                def onSensorChanged(self, event):
                    with lock:
                        if len(samples) < 2048:
                            samples.extend(struct.pack(">Q", time.perf_counter_ns() & ((1 << 64) - 1)))
                            for v in event.values:
                                raw_bits = struct.pack(">f", float(v))
                                samples.extend(raw_bits)

                @java_method("(Landroid/hardware/Sensor;I)V")
                def onAccuracyChanged(self, sensor, accuracy):
                    pass

            listener = MotionListener()
            registered = []
            for stype in (Sensor.TYPE_ACCELEROMETER, Sensor.TYPE_GYROSCOPE, Sensor.TYPE_MAGNETIC_FIELD):
                s = sm.getDefaultSensor(stype)
                if s is not None:
                    sm.registerListener(listener, s, SensorManager.SENSOR_DELAY_FASTEST)
                    registered.append(s)

            if not registered:
                return b"", False

            time.sleep(0.28)
            sm.unregisterListener(listener)

            with lock:
                raw = bytes(samples)
            if len(raw) < 48:
                return b"", False

            diffs = bytes((raw[i] - raw[i - 1]) & 0xFF for i in range(1, len(raw)))
            whitened = von_neumann_whiten(diffs)
            if len(whitened) < 16:
                return b"", False
            return whitened + hashlib.blake2b(raw, digest_size=32).digest(), True
        except Exception:
            return b"", False

    def _collect_camera_frames(self, callback):
        """Kamera sensöründen ardışık 3 kare alıp kare farkı + LSB çıkarır."""
        if platform != "android":
            callback(os.urandom(1024), True)
            return

        from jnius import PythonJavaClass, autoclass, java_method
        Camera = autoclass("android.hardware.Camera")
        SurfaceTexture = autoclass("android.graphics.SurfaceTexture")

        frames = []
        done = [False]

        class PreviewCallback(PythonJavaClass):
            __javainterfaces__ = ["android/hardware/Camera$PreviewCallback"]
            __javacontext__ = "app"

            @java_method("([BLandroid/hardware/Camera;)V")
            def onPreviewFrame(self, data, cam):
                if done[0] or data is None:
                    return
                try:
                    raw = bytes(data)
                    step = max(1, len(raw) // 4096)
                    lsb = bytes(b & 0x03 for b in raw[::step][:4096])
                    frames.append(lsb)
                except Exception:
                    pass

                if len(frames) >= 3:
                    done[0] = True
                    try:
                        cam.setPreviewCallback(None)
                        cam.stopPreview()
                        cam.release()
                    except Exception:
                        pass
                    self._finalize_frames(frames, callback)

            def _finalize_frames(self, f_list, cb):
                combined = bytearray()
                for i in range(len(f_list)):
                    arr = f_list[i]
                    lim = (len(arr) // 4) * 4
                    for j in range(0, lim, 4):
                        packed = arr[j] | (arr[j + 1] << 2) | (arr[j + 2] << 4) | (arr[j + 3] << 6)
                        combined.append(packed)
                    if i > 0:
                        min_l = min(len(f_list[i]), len(f_list[i - 1]))
                        for j in range(0, (min_l // 4) * 4, 4):
                            d0 = (f_list[i][j] ^ f_list[i - 1][j]) & 0x03
                            d1 = (f_list[i][j + 1] ^ f_list[i - 1][j + 1]) & 0x03
                            d2 = (f_list[i][j + 2] ^ f_list[i - 1][j + 2]) & 0x03
                            d3 = (f_list[i][j + 3] ^ f_list[i - 1][j + 3]) & 0x03
                            combined.append(d0 | (d1 << 2) | (d2 << 4) | (d3 << 6))

                out = bytes(combined)
                Clock.schedule_once(lambda dt: cb(out, len(out) >= 128), 0)

        try:
            cam = Camera.open(0)
            tex = SurfaceTexture(10)
            cam.setPreviewTexture(tex)
            cb = PreviewCallback()
            self._cb_ref = cb
            self._tex_ref = tex
            cam.setPreviewCallback(cb)
            cam.startPreview()

            def timeout_fn(dt):
                if not done[0]:
                    done[0] = True
                    try:
                        cam.setPreviewCallback(None)
                        cam.stopPreview()
                        cam.release()
                    except Exception:
                        pass
                    callback(b"", False)

            Clock.schedule_once(timeout_fn, 1.5)
        except Exception:
            callback(b"", False)

    def gather_all(self, on_complete):
        """Kamera, Mikrofon ve Hareket sensörlerini paralel olarak okur."""
        results = {"mic": (b"", False), "motion": (b"", False)}
        bg_done = threading.Event()

        def worker():
            results["mic"] = self._collect_microphone()
            results["motion"] = self._collect_motion_sensors()
            bg_done.set()

        threading.Thread(target=worker, daemon=True).start()

        def on_cam_done(cam_bytes, cam_ok):
            def wait_bg(dt):
                if not bg_done.is_set():
                    Clock.schedule_once(wait_bg, 0.05)
                    return
                mic_bytes, mic_ok = results["mic"]
                mot_bytes, mot_ok = results["motion"]
                on_complete(
                    cam_bytes, cam_ok,
                    mic_bytes, mic_ok,
                    mot_bytes, mot_ok,
                )

            Clock.schedule_once(wait_bg, 0.02)

        self._collect_camera_frames(on_cam_done)


# ================================================================
# KULLANICI ARAYÜZÜ
# ================================================================

class HibritTRNGApp(App):
    def get_save_path(self):
        return os.path.join(self.user_data_dir, "trng_v2_state.json")

    def load_data(self):
        path = self.get_save_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.history = data.get("history", [])
                    seed = data.get("pool_seed", "")
                    if seed:
                        self.pool.load_seed(seed)
                    return
            except Exception:
                pass
        self.history = []

    def save_data(self):
        try:
            os.makedirs(self.user_data_dir, exist_ok=True)
            with open(self.get_save_path(), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "history": self.history,
                        "pool_seed": self.pool.export_seed(),
                    },
                    f,
                )
        except Exception:
            pass

    def build(self):
        self.title = "Hibrit TRNG"
        self.pool = HybridEntropyPool(size=512)
        self.collector = MultiSensorCollector()
        self.busy = False
        self.load_data()

        root = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))

        # 1. Başlık Alanı
        header = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(52), spacing=dp(2))
        header.add_widget(
            Label(
                text="HIBRIT TRNG",
                font_size="22sp",
                bold=True,
                color=(0.88, 0.96, 0.25, 1),
            )
        )
        header.add_widget(
            Label(
                text="4-Sensör Hibrit Entropi • NIST • SHAKE-256",
                font_size="12sp",
                color=(0.55, 0.60, 0.68, 1),
            )
        )
        root.add_widget(header)

        # 2. Büyük Sayı Gösterge Kartı
        result_card = CardBox(
            orientation="vertical",
            bg_color=(0.09, 0.11, 0.15, 1),
            padding=[dp(10), dp(8), dp(10), dp(8)],
            spacing=dp(4),
            size_hint_y=None,
            height=dp(175),
        )
        initial_text = str(self.history[0]) if self.history else "—"
        self.result_lbl = Label(
            text=initial_text,
            font_size="92sp",
            bold=True,
            size_hint_y=1,
            color=(0.24, 0.88, 0.56, 1),
        )
        self.info_lbl = Label(
            text="Kayıtlı geçmiş yüklendi" if self.history else "Aralığı belirleyip butona basın",
            font_size="12sp",
            size_hint_y=None,
            height=dp(22),
            color=(0.58, 0.65, 0.74, 1),
        )
        result_card.add_widget(self.result_lbl)
        result_card.add_widget(self.info_lbl)
        root.add_widget(result_card)

        # 3. Alt / Üst Sınır Giriş Alanı (Varsayılan 0 ve 100, Tam Manuel Kontrol)
        range_row = BoxLayout(orientation="horizontal", spacing=dp(10), size_hint_y=None, height=dp(54))

        min_box = CardBox(orientation="horizontal", padding=[dp(10), dp(6), dp(8), dp(6)], spacing=dp(6))
        min_box.add_widget(
            Label(
                text="Alt:",
                font_size="16sp",
                bold=True,
                size_hint_x=None,
                width=dp(38),
                color=(0.65, 0.72, 0.80, 1),
            )
        )
        self.min_input = ManualNumberInput(
            text="0",
            multiline=False,
            input_type="number",
            halign="left",
            font_size="20sp",
            background_color=(0.04, 0.05, 0.07, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.88, 0.96, 0.25, 1),
        )
        self.min_input.bind(size=self._pad_input)
        min_box.add_widget(self.min_input)

        max_box = CardBox(orientation="horizontal", padding=[dp(10), dp(6), dp(8), dp(6)], spacing=dp(6))
        max_box.add_widget(
            Label(
                text="Üst:",
                font_size="16sp",
                bold=True,
                size_hint_x=None,
                width=dp(38),
                color=(0.65, 0.72, 0.80, 1),
            )
        )
        self.max_input = ManualNumberInput(
            text="100",
            multiline=False,
            input_type="number",
            halign="left",
            font_size="20sp",
            background_color=(0.04, 0.05, 0.07, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.88, 0.96, 0.25, 1),
        )
        self.max_input.bind(size=self._pad_input)
        max_box.add_widget(self.max_input)

        range_row.add_widget(min_box)
        range_row.add_widget(max_box)
        root.add_widget(range_row)

        # 4. Büyük SAYI ÜRET Butonu
        self.btn = Button(
            text="SAYI ÜRET",
            font_size="24sp",
            bold=True,
            size_hint_y=None,
            height=dp(72),
            background_normal="",
            background_color=(0.85, 0.92, 0.12, 1),
            color=(0.05, 0.06, 0.08, 1),
        )
        self.btn.bind(on_release=self.on_generate)
        root.add_widget(self.btn)

        # 5. Geçmiş Başlığı ve [ SIFIRLA ] Butonu
        hist_header = BoxLayout(orientation="horizontal", size_hint_y=None, height=dp(36), spacing=dp(8))
        self.hist_title = Label(
            text="SON ÜRETİMLER (0)",
            font_size="14sp",
            bold=True,
            halign="left",
            valign="middle",
            color=(0.72, 0.77, 0.84, 1),
        )
        self.hist_title.bind(size=self.hist_title.setter("text_size"))

        clear_btn = Button(
            text="[ SIFIRLA ]",
            font_size="13sp",
            bold=True,
            size_hint_x=None,
            width=dp(105),
            background_normal="",
            background_color=(0.16, 0.11, 0.13, 1),
            color=(0.95, 0.35, 0.35, 1),
        )
        clear_btn.bind(on_release=self.clear_history)

        hist_header.add_widget(self.hist_title)
        hist_header.add_widget(clear_btn)
        root.add_widget(hist_header)

        # 6. 4 Sütunlu Kaydırılabilir Geçmiş Sayılar Tablosu
        scroll = ScrollView(size_hint=(1, 1))
        self.history_grid = GridLayout(cols=4, spacing=dp(6), size_hint_y=None)
        self.history_grid.bind(minimum_height=self.history_grid.setter("height"))
        scroll.add_widget(self.history_grid)
        root.add_widget(scroll)

        self.refresh_history_grid()
        Clock.schedule_once(self.ask_permission, 0.4)
        return root

    def _pad_input(self, instance, value):
        pad_y = max(0, (instance.height - instance.line_height) / 2)
        instance.padding = [dp(12), pad_y, dp(8), pad_y]

    def ask_permission(self, dt):
        if platform == "android":
            from android.permissions import Permission, request_permissions
            request_permissions([Permission.CAMERA, Permission.RECORD_AUDIO])

    def clear_history(self, instance):
        self.history.clear()
        self.save_data()
        self.history_grid.clear_widgets()
        self.hist_title.text = "SON ÜRETİMLER (0)"
        self.result_lbl.text = "—"
        self.info_lbl.text = "Geçmiş sıfırlandı"

    def refresh_history_grid(self):
        self.history_grid.clear_widgets()
        self.hist_title.text = f"SON ÜRETİMLER ({len(self.history)})"
        for idx, num in enumerate(self.history):
            cell = HistoryCell(
                text=str(num),
                font_size="20sp",
                bold=True,
                size_hint_y=None,
                height=dp(46),
                color=(0.88, 0.96, 0.25, 1) if idx == 0 else (0.94, 0.96, 0.98, 1),
            )
            self.history_grid.add_widget(cell)

    def on_generate(self, instance):
        if self.busy:
            return

        self.min_input.focus = False
        self.max_input.focus = False

        raw_min = self.min_input.text.strip()
        raw_max = self.max_input.text.strip()

        if not raw_min.lstrip("-").isdigit() or not raw_max.lstrip("-").isdigit():
            self.info_lbl.text = "Alt ve Üst kutulara tam sayı yazın!"
            return

        min_v = int(raw_min)
        max_v = int(raw_max)

        if min_v >= max_v:
            self.info_lbl.text = "Alt değer Üst değerden küçük olmalı!"
            return

        self.busy = True
        self.btn.disabled = True
        self.info_lbl.text = "Kamera + Mikrofon + Hareket okunuyor..."

        def on_sensors_ready(cam_bytes, cam_ok, mic_bytes, mic_ok, mot_bytes, mot_ok):
            clean_cam = von_neumann_whiten(cam_bytes) if cam_bytes else b""
            combined_phys = clean_cam + mic_bytes + mot_bytes
            healthy, q_score = nist_health_and_score(combined_phys)

            packet = (
                b"CAM:" + (cam_bytes if cam_ok else b"")
                + b"|MIC:" + (mic_bytes if mic_ok else b"")
                + b"|MOT:" + (mot_bytes if mot_ok else b"")
                + b"|SYS:" + os.urandom(128)
                + time_jitter_packet()
            )
            self.pool.mix(packet)

            result = self.pool.uniform_int(min_v, max_v)
            self.result_lbl.text = str(result)

            active_tags = []
            if cam_ok:
                active_tags.append("KAM")
            if mic_ok:
                active_tags.append("MİK")
            if mot_ok:
                active_tags.append("HRK")
            if not active_tags:
                active_tags.append("SYS")

            nist_tag = "NIST:OK" if healthy else "NIST:YEDEK"
            self.info_lbl.text = f"{'+'.join(active_tags)} | Kalite: {q_score}/100 | {nist_tag}"

            self.history.insert(0, result)
            self.save_data()
            self.refresh_history_grid()

            self.busy = False
            self.btn.disabled = False

        self.collector.gather_all(on_sensors_ready)


if __name__ == "__main__":
    HibritTRNGApp().run()
