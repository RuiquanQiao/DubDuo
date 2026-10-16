"""BandIt v2 (dialogue / music / effects separation), vendored for inference only.

Model: K. N. Watcharasupat, C.-W. Wu, I. Orife, "Remastering Divide and Remaster: A Cinematic Audio Source
Separation Dataset with Multilingual Support" (2024). Original code: github.com/kwatcharasupat/bandit-v2
(Apache-2.0). This copy: github.com/ZFTurbo/Music-Source-Separation-Training, models/bandit_v2 (MIT),
changed only to drop the pytorch_lightning base class. Weights (downloaded at first use, not shipped):
zenodo.org/records/12701995, checkpoint-multi.ckpt, CC BY-SA 4.0.
"""
from .bandit import Bandit  # noqa: F401
