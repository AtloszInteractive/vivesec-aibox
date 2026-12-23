"""Download pinned model snapshots and verify the large files at image build time."""
import hashlib
import os

import analysis


def verify(path, expected):
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected:
        raise RuntimeError("model digest mismatch: " + os.path.basename(path))


def main():
    from huggingface_hub import snapshot_download
    snapshot_download("google/siglip2-base-patch16-256", revision=analysis.SIGLIP_REV,
                      local_dir=analysis.SIGLIP,
                      allow_patterns=["*.json", "*.txt", "*.model", "*.safetensors"])
    snapshot_download("mobiuslabsgmbh/faster-whisper-large-v3-turbo", revision=analysis.WHISPER_REV,
                      local_dir=analysis.WHISPER, allow_patterns=["*.json", "*.txt", "model.bin"])
    verify(os.path.join(analysis.SIGLIP, "model.safetensors"),
           "6125cacc01fa93bdc98a0c5101cefcd69b2ed1f8ab4f38d86f4ad5984f5dc863")
    verify(os.path.join(analysis.WHISPER, "model.bin"),
           "e76620f83d5f5b69efd3d87e3dc180c1bd21df9fbebacfd4335e5e1efcc018da")
    import onnxruntime
    onnxruntime.disable_telemetry_events()
    from rfdetr.assets.model_weights import download_pretrain_weights
    download_pretrain_weights(analysis.DETECTOR)
    verify(analysis.DETECTOR, analysis.DETECTOR_SHA)


if __name__ == "__main__":
    main()
