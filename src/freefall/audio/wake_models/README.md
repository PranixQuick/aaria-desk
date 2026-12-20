# "Hey Aaria" wake word models

From PranixQuick/pranix-aaria `wakeword/models` (commit with hey_aaria.onnx
sha dd74836e). `hey_aaria.onnx` is Pranix's own detector head; `melspectrogram.onnx`
and `embedding_model.onnx` are openWakeWord's audio front end. All Apache-2.0.
SHA-256 of each is checked at load (`audio/wake.py`, HASHES).
