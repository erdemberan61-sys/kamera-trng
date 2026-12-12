import hashlib
import os
import time
from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.label import Label
from kivy.uix.textinput import TextInput
from kivy.utils import platform

Window.clearcolor = (0.07, 0.08, 0.11, 1)


class CardBox(BoxLayout):
    def __init__(self, bg_color=(0.13, 0.15, 0.20, 1), radius=20, **kwargs):
        super().__init__(**kwargs)
        with self.canvas.before:
            Color(*bg_color)
            self.rect = RoundedRectangle(pos=self.pos, size=self.size, radius=[radius])
        self.bind(pos=self._update, size=self._update)

    def _update(self, *args):
        self.rect.pos = self.pos
        self.rect.size = self.size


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
    def build(self):
        self.title = "Kamera TRNG"
        self.grabber = AndroidCameraGrabber()
        self.busy = False

        root = BoxLayout(orientation="vertical", padding=22, spacing=18)

        header = BoxLayout(orientation="vertical", size_hint_y=None, height=68, spacing=4)
        header.add_widget(
            Label(
                text="GERÇEK RASTGELE SAYI",
                font_size="22sp",
                bold=True,
                color=(0.95, 0.96, 0.98, 1),
            )
        )
        header.add_widget(
            Label(
                text="Kamera Sensör Entropisi + SHA-256",
                font_size="13sp",
                color=(0.55, 0.62, 0.72, 1),
            )
        )
        root.add_widget(header)

        result_card = CardBox(orientation="vertical", padding=20, spacing=8, size_hint_y=0.46)
        self.result_lbl = Label(
            text="—",
            font_size="78sp",
            bold=True,
            color=(0.24, 0.86, 0.56, 1),
        )
        self.info_lbl = Label(
            text="Aralığı seçip butona basın",
            font_size="13sp",
            color=(0.60, 0.67, 0.76, 1),
        )
        result_card.add_widget(self.result_lbl)
        result_card.add_widget(self.info_lbl)
        root.add_widget(result_card)

        range_card = CardBox(
            orientation="horizontal",
            padding=16,
            spacing=14,
            size_hint_y=None,
            height=108,
        )

        min_col = BoxLayout(orientation="vertical", spacing=6)
        min_col.add_widget(Label(text="En Küçük (Min)", font_size="13sp", color=(0.72, 0.77, 0.84, 1)))
        self.min_input = TextInput(
            text="0",
            multiline=False,
            input_filter="int",
            halign="center",
            font_size="22sp",
            background_color=(0.07, 0.08, 0.11, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.24, 0.86, 0.56, 1),
        )
        min_col.add_widget(self.min_input)

        max_col = BoxLayout(orientation="vertical", spacing=6)
        max_col.add_widget(Label(text="En Büyük (Max)", font_size="13sp", color=(0.72, 0.77, 0.84, 1)))
        self.max_input = TextInput(
            text="100",
            multiline=False,
            input_filter="int",
            halign="center",
            font_size="22sp",
            background_color=(0.07, 0.08, 0.11, 1),
            foreground_color=(1, 1, 1, 1),
            cursor_color=(0.24, 0.86, 0.56, 1),
        )
        max_col.add_widget(self.max_input)

        range_card.add_widget(min_col)
        range_card.add_widget(max_col)
        root.add_widget(range_card)

        self.btn = Button(
            text="SAYI ÜRET",
            font_size="20sp",
            bold=True,
            size_hint_y=None,
            height=68,
            background_normal="",
            background_color=(0.18, 0.68, 0.45, 1),
            color=(1, 1, 1, 1),
        )
        self.btn.bind(on_release=self.on_generate)
        root.add_widget(self.btn)

        Clock.schedule_once(self.ask_permission, 0.4)
        return root

    def ask_permission(self, dt):
        if platform == "android":
            from android.permissions import Permission, request_permissions
            request_permissions([Permission.CAMERA])

    def on_generate(self, instance):
        if self.busy:
            return

        try:
            min_v = int(self.min_input.text.strip())
            max_v = int(self.max_input.text.strip())
        except ValueError:
            self.info_lbl.text = "Geçerli tam sayılar girin!"
            return

        if min_v >= max_v:
            self.info_lbl.text = "Min değeri Max'tan küçük olmalı!"
            return

        self.busy = True
        self.btn.disabled = True
        self.info_lbl.text = "Sensör verisi yakalanıyor..."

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
            self.busy = False
            self.btn.disabled = False

        self.grabber.capture(on_frame_ready)


if __name__ == "__main__":
    KameraTRNGApp().run()
