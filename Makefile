# VISR overhaul: test and build the images. The box runs a local registry on 127.0.0.1:5000
# (PIVOT_SETUP.md step 4). The main stack on the box runs localhost:5000/skn/<name>:v0.1, built
# from the main folder (Tata InnoVent). This tree is the overhaul (.visr-overhaul): it never builds
# or pushes skn/* or the tag v0.1 (standing order of 2026-10-15, audit DP-1), so a push from here
# cannot replace an image of the main stack. Its images are visr-overhaul/<name>:dev by default.
.PHONY: help test images push import clean
REG ?= visr-overhaul
TAG ?= dev
REGISTRY ?= localhost:5000
ifeq ($(REG),skn)
$(error REG=skn is the main stack's image name. The overhaul tree never builds or pushes it (.visr-overhaul, audit DP-1))
endif
ifeq ($(TAG),v0.1)
$(error TAG=v0.1 is the main stack's tag. The overhaul tree never builds or pushes it (.visr-overhaul, audit DP-1))
endif
# image-name:build-directory pairs. PIVOT_SETUP.md section 4 builds the same set.
IMAGES = aggregator:aggregator correlation-engine:correlation api:api dashboard:dashboard \
         plant-sim:plant openplc:plc tag-server:scada vplc:vplc
# `make push ONLY="api dashboard"` builds and pushes only those images.
ONLY ?=

help:
	@echo "make test    - pytest (correlation, plant, api, scada, vplc) + aggregator go test"
	@echo "make images  - docker build every VISR image (openplc is a slow source build)"
	@echo "make push    - build, then push every image to the box registry (no sudo)"
	@echo "make import  - fallback without the registry: import into K3s containerd (sudo)"
	@echo "make clean   - remove Python caches and the local aggregator binary"

test:
	cd correlation && python3 -m pytest -q
	cd plant && python3 -m pytest -q
	cd api && python3 -m pytest -q
	cd scada && python3 -m pytest -q
	cd vplc && python3 -m pytest -q
	-cd aggregator && go test ./...

images:
	@for p in $(IMAGES); do n=$${p%%:*}; d=$${p#*:}; \
	  if [ -n "$(ONLY)" ] && ! echo " $(ONLY) " | grep -q " $$n "; then continue; fi; \
	  echo ">> build $(REG)/$$n:$(TAG) from $$d/"; docker build -t $(REG)/$$n:$(TAG) $$d || exit 1; done

push: images
	@for p in $(IMAGES); do n=$${p%%:*}; \
	  if [ -n "$(ONLY)" ] && ! echo " $(ONLY) " | grep -q " $$n "; then continue; fi; \
	  docker tag $(REG)/$$n:$(TAG) $(REGISTRY)/$(REG)/$$n:$(TAG) && docker push -q $(REGISTRY)/$(REG)/$$n:$(TAG) || exit 1; done

import: images
	@for p in $(IMAGES); do n=$${p%%:*}; docker save $(REG)/$$n:$(TAG) | sudo k3s ctr images import - || exit 1; done

clean:
	find . -name __pycache__ -type d -exec rm -rf {} + 2>/dev/null; true
	rm -f aggregator/aggregator
