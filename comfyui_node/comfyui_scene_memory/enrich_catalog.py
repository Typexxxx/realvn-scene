"""Optional one-time Civitai enrichment for sidecars already linked to exact versions."""

import argparse
import json
import re
import urllib.error
import urllib.request
from pathlib import Path


def enrich(root):
    for sidecar in root.rglob("*.metadata.json"):
        try:
            local = json.loads(sidecar.read_text(encoding="utf-8-sig"))
            civitai = local.get("civitai") or {}
            if local.get("modelDescription") or civitai.get("description") or local.get("exclude"):
                continue
            version = str(civitai.get("id") or "")
            if not version:
                match = re.search(r"(?:https?://(?:www\.)?civitai\.com/[^\s]+[?&]modelVersionId=)(\d+)",
                                  str(local.get("notes") or ""))
                version = match[1] if match else ""
            if not version.isdecimal():
                continue
            target = sidecar.with_name(sidecar.name.removesuffix(".metadata.json") + ".scene-memory-civitai.json")
            if target.exists():
                continue
            req = urllib.request.Request(f"https://civitai.com/api/v1/model-versions/{version}",
                                         headers={"User-Agent":"ComfyUI-Scene-Memory/1.1"})
            with urllib.request.urlopen(req, timeout=10) as reply:
                payload = json.loads(reply.read(4_000_000))
            if str(payload.get("id")) != version:
                continue
            fields = {key: payload[key] for key in ("id", "description", "baseModel", "trainedWords") if key in payload}
            temp = target.with_suffix(".tmp")
            temp.write_text(json.dumps(fields, ensure_ascii=False), encoding="utf-8")
            temp.replace(target)
            print(f"Cached version {version}")
        except (OSError, ValueError, TypeError, AttributeError) as err:
            print(f"Skipped {sidecar.name}: {err}")
            if isinstance(err, urllib.error.HTTPError) and err.code == 429:
                break


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("lora_directory", type=Path)
    enrich(cli.parse_args().lora_directory)
