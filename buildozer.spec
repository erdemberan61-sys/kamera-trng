[app]
title = Kamera TRNG
package.name = kameratrng
package.domain = org.erdem.trng
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 1.0

requirements = python3==3.10.12,hostpython3==3.10.12,kivy==2.3.0,pyjnius==1.6.1,android

orientation = portrait
fullscreen = 0

android.permissions = CAMERA
android.api = 33
android.minapi = 21
android.ndk = 25b
android.archs = arm64-v8a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 1
