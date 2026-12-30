"""Temporary: pictures of a CI machine as check runs («Picture: name 1/3»), base64: artifacts can't be read from here."""

import base64
import io
import json
import os
import sys
import urllib.request
from pathlib import Path

from PIL import Image

PART = 60000
for path in sorted(Path(sys.argv[1]).glob("*.png")):
    picture = Image.open(path).convert("RGB")
    data = io.BytesIO()
    picture.save(data, "JPEG", quality=72, optimize=True)
    text = base64.b64encode(data.getvalue()).decode()
    parts = [text[i:i + PART] for i in range(0, len(text), PART)]
    print(path.name, picture.size, len(text), len(parts))
    for number, part in enumerate(parts, 1):
        body = {"name": f"Picture: {path.stem} {number}/{len(parts)}", "head_sha": os.environ["GITHUB_SHA"], "status": "completed",
                "conclusion": "neutral", "output": {"title": path.stem, "summary": "base64 of a JPEG", "text": part}}
        request = urllib.request.Request(
            f"https://api.github.com/repos/{os.environ['GITHUB_REPOSITORY']}/check-runs", json.dumps(body).encode(),
            {"Authorization": f"Bearer {os.environ['GH_TOKEN']}", "Accept": "application/vnd.github+json"})
        urllib.request.urlopen(request, timeout=30).close()
