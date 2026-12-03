import json
import os
import shutil
import string
import subprocess
import sys
from pathlib import Path


def get_duration(filepath: Path) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "json", str(filepath)
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=True)
    data = json.loads(res.stdout)
    return float(data["format"]["duration"])


def index_to_label(idx: int) -> str:
    """0 -> A, 1 -> B ... 25 -> Z, 26 -> AA"""
    letters = string.ascii_uppercase
    label = ""
    n = idx
    while True:
        label = letters[n % 26] + label
        n = n // 26 - 1
        if n < 0:
            break
    return label


def split_mp4_lossless(input_path: Path, out_dir: Path, max_mb: int = 1900):
    out_dir.mkdir(parents=True, exist_ok=True)
    max_bytes = max_mb * 1024 * 1024
    total_size = input_path.stat().st_size

    # Agar poori file pehle se <= 1.9 GB hai
    if total_size <= max_bytes:
        dest = out_dir / "Part_A.mp4"
        shutil.copy2(input_path, dest)
        print(f"File {max_mb} MB se choti hai, direct save kiya: {dest}")
        return

    total_duration = get_duration(input_path)
    print(f"Total size: {total_size / (1024**3):.2f} GB | Total duration: {total_duration:.2f}s")

    start_sec = 0.0
    part_idx = 0

    while start_sec < total_duration - 2.0:
        label = index_to_label(part_idx)
        out_file = out_dir / f"Part_{label}.mp4"

        cmd = [
            "ffmpeg", "-y",
            "-ss", f"{start_sec:.3f}",
            "-i", str(input_path),
            "-map", "0:v:0",
            "-map", "0:a?",
            "-c", "copy",
            "-fs", str(max_bytes),
            "-avoid_negative_ts", "make_zero",
            "-movflags", "+faststart",
            str(out_file),
        ]

        print(f"Creating {out_file.name} from {start_sec:.2f}s ...")
        subprocess.run(cmd, check=True)

        if not out_file.exists() or out_file.stat().st_size < 10240:
            if out_file.exists():
                out_file.unlink()
            break

        chunk_dur = get_duration(out_file)
        chunk_mb = out_file.stat().st_size / (1024 * 1024)
        print(f"Saved {out_file.name}: {chunk_mb:.1f} MB | {chunk_dur:.2f}s")

        if chunk_dur < 1.0:
            print("Chunk duration bahut kam hai, loop khatam kar rahe hain.")
            break

        start_sec += chunk_dur
        part_idx += 1


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python3 split_mp4.py <input.mp4> <output_dir> [max_mb]")
        sys.exit(1)

    in_file = Path(sys.argv[1])
    out_folder = Path(sys.argv[2])
    limit_mb = int(sys.argv[3]) if len(sys.argv) > 3 else 1900

    split_mp4_lossless(in_file, out_folder, limit_mb)
  
