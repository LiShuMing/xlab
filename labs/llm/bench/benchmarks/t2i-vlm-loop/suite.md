---
suite: t2i-vlm-loop
tier: special
order: 80
modality: image-gen+vision
runner: t2i_vlm
description: Opt-in Text-to-Image (qwen-image-3.0-pro) -> PNG check + VLM verification
---

## Overview

Closed-loop multimodal check: generate image from prompt, verify PNG header, then judge via VLM.
