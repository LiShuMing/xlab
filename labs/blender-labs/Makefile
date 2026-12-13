PYTHON ?= python3
BLENDER ?= blender
OUT_ROOT := .local

.PHONY: help doctor doctor-eevee test preview-01 video-01 open-01 preview-02 video-02 open-02 clean

help:
	@echo "blender-labs targets:"
	@echo "  make doctor         Inspect Blender version, bundled Python, GPU backends, 5.x APIs"
	@echo "  make doctor-eevee   Run doctor including a tiny headless EEVEE smoke render"
	@echo "  make test           Run offline unit tests (stdlib only; skips live Blender smoke if absent)"
	@echo "  make preview-01     Build 01-gyroscope .blend + 720p Cycles preview PNG + scene JSON"
	@echo "  make video-01       Render 01-gyroscope 4s seamless loop MP4 (Cycles GPU)"
	@echo "  make open-01        Open 01-gyroscope .blend in Blender GUI (macOS)"
	@echo "  make preview-02     Build 02-sun-earth-moon .blend + dual EEVEE preview PNGs + scene JSON"
	@echo "  make video-02       Render 02-sun-earth-moon dual-camera 6s 720p MP4s (EEVEE)"
	@echo "  make open-02        Open 02-sun-earth-moon .blend in Blender GUI (macOS)"
	@echo "  make clean          Remove generated .local/ outputs"

doctor:
	$(PYTHON) scripts/doctor.py

doctor-eevee:
	$(PYTHON) scripts/doctor.py --check-eevee

test:
	$(PYTHON) -m unittest discover -s tests -v

preview-01:
	$(BLENDER) --background --python 01-gyroscope/gyro_demo.py -- \
		--mode preview --out-dir $(OUT_ROOT)/01-gyroscope

video-01:
	$(BLENDER) --background --python 01-gyroscope/gyro_demo.py -- \
		--mode video --frames 96 --fps 24 --width 960 --height 540 --samples 16 \
		--out-dir $(OUT_ROOT)/01-gyroscope

open-01:
	open -a Blender $(OUT_ROOT)/01-gyroscope/demo_scene.blend

preview-02:
	$(BLENDER) --background --python 02-sun-earth-moon/sun_earth_moon.py -- \
		--mode preview --out-dir $(OUT_ROOT)/02-sun-earth-moon

video-02:
	$(BLENDER) --background --python 02-sun-earth-moon/sun_earth_moon.py -- \
		--mode video --camera both --frames 144 --fps 24 --width 1280 --height 720 \
		--out-dir $(OUT_ROOT)/02-sun-earth-moon

open-02:
	open -a Blender $(OUT_ROOT)/02-sun-earth-moon/sun_earth_moon.blend

clean:
	rm -rf $(OUT_ROOT)
