import hashlib
import json
import os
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


class AutoSelectInput(TextInput):
    def on_focus(self, instance, value):
        if value:
            Clock.schedule_once(lambda dt: self.select_all(), 0.05)


class AndroidCameraGrabber:
    def __init__(self):
        self.last_frame = None
        self.done = False

    def capture(self, callback):
        if platform != "android":
            callback(os.urandom(1024))
            return

        from jnius import PythonJavaClass, autoclass, java_method

        Camera = autoclass("android.hardware.Camera")
        SurfaceTexture = autoclass("android.graphics.SurfaceTexture")

        self.last_frame = None
        self.done = False
        outer = self

        class PreviewCallback(PythonJavaClass):
            __javainterfaces__ = ["android/hardware/Camera$PreviewCallback"]
            __javacontext__ = "app"

            @java_method("([BLandroid/hardware/Camera;)V")
            def onPreviewFrame(self, data, cam):
                if not outer.done and data is not None:
                    outer.done = True
                    try:
                        outer.last_frame = bytes(data)
                    except Exception:
                        outer.last_frame = os.urandom(512)
                    try:
                        cam.setPreviewCallback(None)
                        cam.stopPreview()
                        cam.release()
                    except Exception:
                        pass
                    Clock.schedule_once(lambda dt: callback(outer.last_frame), 0)

        try:
            cam = Camera.open(0)
            tex = SurfaceTexture(10)
            cam.setPreviewTexture(tex)
            cb = PreviewCallback()
            self._cb_ref = cb
            self._tex_ref = tex
            cam.setPreviewCallback(cb)
            cam.startPreview()

            def fallback_timeout(dt):
                if not outer.done:
                    outer.done = True
                    try:
                        cam.setPreviewCallback(None)
                        cam.stopPreview()
                        cam.release()
                    except Exception:
                        pass
                    callback(b"")

            Clock.schedule_once(fallback_timeout, 1.5)
        except Exception:
            callback(b"")


class KameraTRNGApp(App):
    def get_save_path(self):
        return os.path.join(self.user_data_dir, "trng_history.json")

    def load_data(self):
        path = self.get_save_path()
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.history = data.get("history", [])
                    self.saved_min = str(data.get("min", "0"))
                    self.saved_max = str(data.get("max", "100"))
                    return
            except Exception:
                pass
        self.history = []
        self.saved_min = "0"
        self.saved_max = "100"

    def save_data(self):
        try:
            os.makedirs(self.user_data_dir, exist_ok=True)
            with open(self.get_save_path(), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "history": self.history,
                        "min": self.min_input.text.strip(),
                        "max": self.max_input.text.strip(),
                    },
                    f,
                )
        except Exception:
            pass

    def build(self):
        self.title = "Kamera TRNG"
        self.grabber = AndroidCameraGrabber()
        self.busy = False
        self.load_data()

        root = BoxLayout(orientation="vertical", padding=dp(14), spacing=dp(10))

        # 1. Başlık Alanı
        header = BoxLayout(orientation="vertical", size_hint_y=None, height=dp(52), spacing=dp(2))
        header.add_widget(
            Label(
                text="KAMERA TRNG",
                font_size="22sp",
                bold=True,
                color=(0.88, 0.96, 0.25, 1),
            )
        )
        header.add_widget(
            Label(
                text="Gerçek Rastgele Sayı Üreteci (SHA-256)",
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

        # 3. Alt / Üst Sınır Giriş Alanı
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
        self.min_input = AutoSelectInput(
            text=self.saved_min,
            multiline=False,
            input_type="number",
            input_filter="int",
            halign="center",
            font_size="20sp",
            background_color=(0.04, 0.05, 0.07, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.88, 0.96, 0.25, 1),
            selection_color=(0.24, 0.88, 0.56, 0.35),
        )
        self.min_input.bind(size=self._center_input)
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
        self.max_input = AutoSelectInput(
            text=self.saved_max,
            multiline=False,
            input_type="number",
            input_filter="int",
            halign="center",
            font_size="20sp",
            background_color=(0.04, 0.05, 0.07, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.88, 0.96, 0.25, 1),
            selection_color=(0.24, 0.88, 0.56, 0.35),
        )
        self.max_input.bind(size=self._center_input)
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

    def _center_input(self, instance, value):
        pad_y = max(0, (instance.height - instance.line_height) / 2)
        instance.padding = [dp(4), pad_y, dp(4), pad_y]

    def ask_permission(self, dt):
        if platform == "android":
            from android.permissions import Permission, request_permissions
            request_permissions([Permission.CAMERA])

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

        try:
            min_v = int(self.min_input.text.strip())
            max_v = int(self.max_input.text.strip())
        except ValueError:
            self.info_lbl.text = "Geçerli tam sayılar girin!"
            return

        if min_v >= max_v:
            self.info_lbl.text = "Alt değer Üst değerden küçük olmalı!"
            return

        self.busy = True
        self.btn.disabled = True
        self.info_lbl.text = "Sensör okunuyor..."

        def on_frame_ready(frame_bytes):
            pool = bytearray()
            if frame_bytes:
                pool.extend(frame_bytes)
            pool.extend(os.urandom(32))
            pool.extend(str(time.time_ns()).encode("utf-8"))

            digest = hashlib.sha256(pool).digest()
            big_num = int.from_bytes(digest, byteorder="big")
            result = min_v + (big_num % (max_v - min_v + 1))

            self.result_lbl.text = str(result)
            cam_kb = len(frame_bytes) // 1024
            self.info_lbl.text = f"Sensör: {cam_kb} KB | SHA-256: {digest.hex()[:10].upper()}"

            self.history.insert(0, result)
            self.save_data()
            self.refresh_history_grid()

            self.busy = False
            self.btn.disabled = False

        self.grabber.capture(on_frame_ready)


if __name__ == "__main__":
    KameraTRNGApp().run()
