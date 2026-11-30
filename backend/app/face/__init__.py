"""The Face Engine's server side: how a character is made, checked and drawn as a still. Plain Python, no dependency, no Node, no GPU, no network.

  geometry.py   the strict checker for a character definition (the renderer's contract, plus Echo's own rules about room for the eyes)
  generator.py  a character from a seed: curated silhouettes and palette, deterministic, distinguishable from the ones already in use
  portrait.py   the canonical neutral portrait, drawn from the stored definition

Where a character is kept and who may change it is app/services/face_service.py. The browser side is face-engine/web.
"""
VERSION = "0.1.0"            # the Face Engine's own version. It is not the upstream renderer's version and not the definition contract's: see face-engine/docs/versioning.md
CONTRACT = 1                 # the Open Bot Avatar definition contract the definitions satisfy
UPSTREAM = {"name": "open-bot-avatar", "version": "0.5.2", "revision": "e10afe49d46da8ffcc6545f5d6e8ba1de4ea8c5d", "licence": "MIT"}
