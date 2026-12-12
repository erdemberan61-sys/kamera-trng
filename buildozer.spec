[app]
title = Hibrit TRNG
package.name = kameratrng
package.domain = org.erdem.trng
source.dir = .
source.include_exts = py,png,jpg,kv,atlas
version = 1.0
icon.filename = %(source.dir)s/icon.png

requirements = python3,kivy==2.3.1,pyjnius,android

orientation = portrait
fullscreen = 0

android.permissions = CAMERA,RECORD_AUDIO
android.api = 33
android.minapi = 21
android.ndk = 25b
android.archs = arm64-v8a
android.accept_sdk_license = True

[buildozer]
log_level = 2
warn_on_root = 0
