"""
mov_to_gif.py — convert .mov / .mp4 files into .gif files.
Run this first, then run convert_gif.py on the resulting .gif.

Requires: pip install opencv-python pillow numpy
Optional: pip install "rembg[cpu]"  (for background removal)
"""
from PIL import Image, ImageFilter
import numpy as np
import os

try:
    import cv2
except ImportError:
    raise SystemExit("opencv-python not installed — run: pip install opencv-python")

try:
    from rembg import remove as _rembg_remove, new_session as _rembg_session
    _REMBG_OK = True
except ImportError:
    _REMBG_OK = False

# ===== Tuning knobs =====
OUTPUT_FPS  = 12     # frames per second to sample from the video
LOOP        = 0      # GIF loop count (0 = infinite)
REMOVE_BG   = False  # cut background and crop tight to subject (pip install "rembg[cpu]")
CROP_PAD    = 12     # pixels of padding around the subject bounding box
BG_COLOR    = (255, 255, 255)  # composite subject onto this color; None = keep transparent

VIDEO_EXTS = {".mov", ".mp4"}

def extract_frames(path: str, fps: int) -> tuple[list[Image.Image], int]:
    cap = cv2.VideoCapture(path)
    if not cap.isOpened():
        raise IOError(f"Cannot open: {path}")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    step = max(1, round(src_fps / fps))
    delay_ms = max(20, round(step * 1000 / src_fps))
    frames: list[Image.Image] = []
    idx = 0
    while True:
        ret, bgr = cap.read()
        if not ret:
            break
        if idx % step == 0:
            rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
            frames.append(Image.fromarray(rgb).convert("RGBA"))
        idx += 1
    cap.release()
    if not frames:
        raise RuntimeError(f"No frames extracted from {path}")
    return frames, delay_ms

def remove_bg_frames(frames: list[Image.Image]) -> list[Image.Image]:
    """Remove background from every frame using rembg (neural net)."""
    if not _REMBG_OK:
        print("   ⚠️  rembg not installed — skipping bg removal (pip install \"rembg[cpu]\")")
        return frames
    session = _rembg_session("u2net")
    out = []
    for i, f in enumerate(frames):
        print(f"   bg remove  : frame {i+1}/{len(frames)}", end="\r")
        out.append(_rembg_remove(f.convert("RGBA"), session=session))
    print()
    return out

def flatten_on_bg(frames: list[Image.Image], color: tuple) -> list[Image.Image]:
    """Composite RGBA frames onto a solid background color."""
    out = []
    for f in frames:
        bg = Image.new("RGBA", f.size, color + (255,))
        bg.paste(f, mask=f.split()[3])
        out.append(bg)
    return out

def autocrop_to_subject(frames: list[Image.Image], pad: int = CROP_PAD) -> list[Image.Image]:
    union_bb = None
    for f in frames:
        bb = f.split()[3].getbbox()
        if bb:
            union_bb = bb if union_bb is None else (
                min(union_bb[0], bb[0]), min(union_bb[1], bb[1]),
                max(union_bb[2], bb[2]), max(union_bb[3], bb[3]),
            )
    if not union_bb:
        return frames
    W, H = frames[0].size
    x0 = max(0, union_bb[0] - pad)
    y0 = max(0, union_bb[1] - pad)
    x1 = min(W, union_bb[2] + pad)
    y1 = min(H, union_bb[3] + pad)
    print(f"   crop       : {W}×{H} → {x1-x0}×{y1-y0}")
    return [f.crop((x0, y0, x1, y1)) for f in frames]

def rgba_to_gif_frame(img: Image.Image) -> Image.Image:
    """Convert RGBA to palette image with transparency index 0."""
    alpha = np.array(img.split()[3])
    # Quantize the RGB part to 255 colors; reserve index 0 for transparency
    rgb = img.convert("RGB")
    pal = rgb.quantize(colors=255, method=Image.Quantize.FASTOCTREE)
    arr = np.array(pal, dtype=np.uint8)
    # Shift all color indices up by 1 so index 0 is free
    arr = arr + 1
    arr[alpha < 128] = 0
    result = Image.fromarray(arr, mode="P")
    # Build palette: slot 0 = transparent black, slots 1-255 = original palette
    orig_pal = pal.getpalette()  # 768 values (256 * 3)
    new_pal = [0, 0, 0] + orig_pal[:255 * 3]
    result.putpalette(new_pal)
    result.info["transparency"] = 0
    return result

def save_gif(frames: list[Image.Image], delay_ms: int, out_path: str) -> None:
    has_alpha = any(f.mode == "RGBA" for f in frames)
    if has_alpha:
        gif_frames = [rgba_to_gif_frame(f.convert("RGBA")) for f in frames]
        disposal = 2  # restore to background between frames
    else:
        gif_frames = [f.convert("RGB").convert("P", palette=Image.ADAPTIVE, colors=256) for f in frames]
        disposal = 0

    gif_frames[0].save(
        out_path,
        save_all=True,
        append_images=gif_frames[1:],
        duration=delay_ms,
        loop=LOOP,
        disposal=disposal,
        optimize=False,
    )

def main() -> None:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    videos = sorted(
        f for f in os.listdir(script_dir)
        if not f.startswith(".")
        and os.path.splitext(f.lower())[1] in VIDEO_EXTS
    )
    if not videos:
        print(f"No files found ({', '.join(sorted(VIDEO_EXTS))}) in {script_dir}")
        return

    for name in videos:
        base = os.path.splitext(name)[0]
        out_path = os.path.join(script_dir, base + ".gif")
        print(f"\n🎬 {name}")
        try:
            frames, delay_ms = extract_frames(os.path.join(script_dir, name), OUTPUT_FPS)
            print(f"   extracted  : {len(frames)} frames @ {1000 // delay_ms} fps")
            if REMOVE_BG:
                frames = remove_bg_frames(frames)
                frames = autocrop_to_subject(frames)
                if BG_COLOR is not None:
                    frames = flatten_on_bg(frames, BG_COLOR)
            save_gif(frames, delay_ms, out_path)
            size_kb = os.path.getsize(out_path) / 1024
            print(f"   → {base}.gif  ({size_kb:.0f} KB, {len(frames)} frames)")
            print(f"   Run convert_gif.py to encode for WoW.")
        except Exception as e:
            print(f"   ❌ skipped — {e}")

if __name__ == "__main__":
    main()
