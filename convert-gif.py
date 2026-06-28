from PIL import Image, ImageChops, ImageFilter, ImageSequence, ImageStat
from typing import List, Tuple
import os

try:
    from rembg import remove as _rembg_remove, new_session as _rembg_session
    _REMBG_OK = True
except ImportError:
    _REMBG_OK = False

# ===== Tuning knobs =====
W_GIF         = 130   # canvas width in pixels (lower = smaller per frame)
MERGE_TOL     = 4     # Manhattan color distance for run-length merging
PALETTE_SIZE  = 64    # global palette colors shared across all frames
TARGET_KB     = 210   # total output budget across all frames
TARGET_FRAMES = 22    # max frames to keep — humans can't feel drops above ~10fps (≤100ms/frame)
DIFF_THRESH   = 6.0   # mean pixel diff (0–255) to consider two frames identical
REMOVE_BG     = False  # cut background and crop tight to subject (requires: pip install "rembg[cpu]")
CROP_PAD      = 12    # pixels of padding around the subject bounding box
BG_COLOR      = None           

VIDEO_EXTS = {".gif"}

RESAMPLE = Image.LANCZOS
FLIP_Y   = True

# ===== base62 (identical to convert.py) =====
CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"

def to_base62(n: int, length: int = 5) -> str:
    s = ""
    for _ in range(length):
        s = CHARS[n % 62] + s
        n //= 62
    return s

def build_palette(frames: List[Image.Image], w: int) -> List[Tuple[int, int, int]]:
    """Collect all non-transparent pixels across all frames and build one global palette."""
    all_rgb: List[Tuple[int, int, int]] = []
    for img in frames:
        src_w, src_h = img.size
        h = max(1, int(round(src_h * w / src_w)))
        r_img = img.convert("RGBA").filter(ImageFilter.SHARPEN).resize((w, h), RESAMPLE)
        pix = r_img.load()
        for y in range(h):
            for x in range(w):
                rr, gg, bb, a = pix[x, y]
                if a >= 8:
                    all_rgb.append((rr, gg, bb))
    if not all_rgb:
        return [(0, 0, 0)] * PALETTE_SIZE
    combined = Image.new("RGB", (len(all_rgb), 1))
    combined.putdata(all_rgb)
    pal_img = combined.convert("P", palette=Image.ADAPTIVE, colors=PALETTE_SIZE)
    raw = pal_img.getpalette() or []
    # Newer Pillow may return fewer than 256×3 values; pad to guarantee PALETTE_SIZE entries.
    raw = raw + [0] * max(0, PALETTE_SIZE * 3 - len(raw))
    return [(raw[i * 3], raw[i * 3 + 1], raw[i * 3 + 2]) for i in range(PALETTE_SIZE)]

def encode_frame(
    img: Image.Image,
    palette: List[Tuple[int, int, int]],
    w: int = W_GIF,
    tol: int = MERGE_TOL,
) -> Tuple[str, int]:
    """Encode one frame as concatenated 5-char base62 blocks (direct — no decimal intermediary)."""
    img = img.convert("RGBA").filter(ImageFilter.SHARPEN)
    src_w, src_h = img.size
    h = max(1, int(round(src_h * w / src_w)))
    img = img.resize((w, h), RESAMPLE)

    # Quantize to the global palette (no dither for cleaner RLE)
    # PIL's quantize() requires a 256-entry palette. We cycle our PALETTE_SIZE colors
    # to fill all 256 slots, then use `% PALETTE_SIZE` on the returned index so that
    # any slot PIL chooses maps back to the correct real palette entry.
    pal_cycle = (palette * ((256 // PALETTE_SIZE) + 1))[:256]
    pal_flat = [v for rr, gg, bb in pal_cycle for v in (rr, gg, bb)]
    pal_ref = Image.new("P", (1, 1))
    pal_ref.putpalette(pal_flat)
    quantized = img.convert("RGB").quantize(palette=pal_ref, dither=0)

    pix_a = img.load()       # RGBA for alpha
    pix_q = quantized.load() # palette index (may exceed PALETTE_SIZE — use %)

    parts: List[str] = []
    run_count = 0
    for y in range(h):
        y_out = (h - 1 - y) if FLIP_Y else y
        x = 0
        while x < w:
            if pix_a[x, y][3] < 8:
                x += 1
                continue
            c0 = pix_q[x, y] % PALETTE_SIZE
            x1 = x
            x += 1
            while x < w:
                if pix_a[x, y][3] < 8:
                    break
                c2 = pix_q[x, y] % PALETTE_SIZE
                if c2 != c0:
                    r0, g0, b0 = palette[c0]
                    r2, g2, b2 = palette[c2]
                    if abs(r2 - r0) + abs(g2 - g0) + abs(b2 - b0) > tol:
                        break
                x += 1
            # pack: n = ((x1*H + y_out)*W + (dx-1))*PALETTE_SIZE + c
            n = ((x1 * h + y_out) * w + (x - x1 - 1)) * PALETTE_SIZE + c0
            parts.append(to_base62(n, 5))
            run_count += 1
    return "".join(parts), run_count

# ===== GIF utilities =====
def extract_gif_frames(path: str) -> Tuple[List[Image.Image], List[int]]:
    """Extract composited RGBA frames and per-frame delays (ms).

    Handles disposal methods 0/1 (overlay), 2 (clear to bg), 3 (restore prev).
    """
    frames: List[Image.Image] = []
    delays: List[int] = []
    with Image.open(path) as gif:
        bg = Image.new("RGBA", gif.size, (0, 0, 0, 0))
        canvas = bg.copy()
        prev_canvas = bg.copy()
        for frame in ImageSequence.Iterator(gif):
            delay = max(int(frame.info.get("duration", 100)), 20)
            delays.append(delay)
            disposal = getattr(frame, "disposal_method", 0)
            canvas.paste(frame.convert("RGBA"), (0, 0), frame.convert("RGBA"))
            frames.append(canvas.copy())
            if disposal == 2:
                canvas = bg.copy()
            elif disposal == 3:
                canvas = prev_canvas.copy()
            else:
                prev_canvas = canvas.copy()
    return frames, delays

def remove_bg_frames(frames: List[Image.Image]) -> List[Image.Image]:
    """Remove background from every frame using rembg (neural net)."""
    if not _REMBG_OK:
        print("    ⚠️  rembg not installed — skipping bg removal (pip install \"rembg[cpu]\")")
        return frames
    session = _rembg_session("u2net")
    out = []
    for i, f in enumerate(frames):
        print(f"    bg remove  : frame {i+1}/{len(frames)}", end="\r")
        out.append(_rembg_remove(f.convert("RGBA"), session=session))
    print()
    return out

def autocrop_to_subject(frames: List[Image.Image], pad: int = CROP_PAD) -> List[Image.Image]:
    """Crop all frames to the union bounding box of non-transparent pixels."""
    union_bb = None
    for f in frames:
        bb = f.split()[3].getbbox()  # alpha channel bounding box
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
    cropped = [f.crop((x0, y0, x1, y1)) for f in frames]
    print(f"    crop       : {W}×{H} → {x1-x0}×{y1-y0}")
    return cropped

def flatten_on_bg(frames: List[Image.Image], color: tuple) -> List[Image.Image]:
    """Composite RGBA frames onto a solid background color."""
    out = []
    for f in frames:
        bg = Image.new("RGBA", f.size, color + (255,))
        bg.paste(f, mask=f.split()[3])
        out.append(bg)
    return out

def mean_diff(a: Image.Image, b: Image.Image) -> float:
    """Mean absolute per-channel pixel difference (0–255 scale)."""
    diff = ImageChops.difference(a.convert("RGB"), b.convert("RGB"))
    stat = ImageStat.Stat(diff)
    return sum(stat.mean) / len(stat.mean)

def deduplicate(
    frames: List[Image.Image], delays: List[int]
) -> Tuple[List[Image.Image], List[int]]:
    """Merge consecutive near-identical frames, accumulating their delays."""
    out_f = [frames[0]]
    out_d = [delays[0]]
    for i in range(1, len(frames)):
        if mean_diff(frames[i], out_f[-1]) < DIFF_THRESH:
            out_d[-1] += delays[i]          # absorb delay, discard frame
        else:
            out_f.append(frames[i])
            out_d.append(delays[i])
    return out_f, out_d

def thin(
    frames: List[Image.Image], delays: List[int], factor: int = 2, target: int = 0
) -> Tuple[List[Image.Image], List[int]]:
    """Keep the most visually distinct frames (motion-adaptive), discarding near-still ones."""
    n = target if target > 0 else max(1, len(frames) // factor)
    n = max(1, n)
    if n >= len(frames):
        return frames, delays
    # score each frame by how much it differs from its predecessor
    scores = [float("inf")] + [
        mean_diff(frames[i], frames[i - 1]) for i in range(1, len(frames))
    ]
    # always keep frame 0; fill remaining slots with highest-motion frames
    indices = sorted(
        [0] + sorted(range(1, len(frames)), key=lambda i: scores[i], reverse=True)[: n - 1]
    )
    out_f = [frames[i] for i in indices]
    # accumulate skipped frame delays into the next kept frame
    out_d = [
        sum(delays[idx : (indices[j + 1] if j + 1 < len(indices) else len(frames))])
        for j, idx in enumerate(indices)
    ]
    return out_f, out_d

def encode_all(
    frames: List[Image.Image], palette: List[Tuple[int, int, int]], tol: int, w: int = W_GIF
) -> Tuple[List[str], float]:
    encoded = [encode_frame(f, palette, w=w, tol=tol)[0] for f in frames]
    return encoded, sum(len(e) for e in encoded) / 1024

def bsearch_width(
    frames: List[Image.Image], palette: List[Tuple[int, int, int]], tol: int, lo: int = 48
) -> Tuple[List[str], float, int]:
    """Binary search for the widest width ≤ TARGET_KB."""
    hi = W_GIF - 1
    best_enc, best_kb, best_w = None, float("inf"), lo - 1
    while lo <= hi:
        mid = (lo + hi) // 2
        enc_try, kb_try = encode_all(frames, palette, tol, w=mid)
        if kb_try <= TARGET_KB:
            best_enc, best_kb, best_w = enc_try, kb_try, mid
            lo = mid + 1
        else:
            hi = mid - 1
    return best_enc, best_kb, best_w

def main() -> None:
    script_dir = os.path.dirname(os.path.abspath(__file__))
    media = sorted(
        f for f in os.listdir(script_dir)
        if not f.startswith(".")
        and os.path.splitext(f.lower())[1] in VIDEO_EXTS
    )
    if not media:
        print(f"❌ No files found ({', '.join(sorted(VIDEO_EXTS))}).")
        return

    for name in media:
        print(f"\n🎞  {name}")
        try:
            raw_frames, raw_delays = extract_gif_frames(os.path.join(script_dir, name))
        except Exception as e:
            print(f"    ❌ skipped — {e}")
            continue
        print(f"    raw frames : {len(raw_frames)}")

        if REMOVE_BG:
            raw_frames = remove_bg_frames(raw_frames)
            raw_frames = autocrop_to_subject(raw_frames)
            if BG_COLOR is not None:
                raw_frames = flatten_on_bg(raw_frames, BG_COLOR)

        # Pass 1 — remove near-duplicate frames
        final_w = W_GIF   # tracks the effective encode width through all passes
        frames, delays = deduplicate(raw_frames, raw_delays)
        dropped = len(raw_frames) - len(frames)
        if dropped:
            print(f"    dedup      : -{dropped} duplicates → {len(frames)} frames")

        # Build one global palette from all frames at W_GIF
        palette = build_palette(frames, W_GIF)
        print(f"    palette    : {PALETTE_SIZE} colors (global)")

        # Pass 2 — encode at default quality
        encoded, total_kb = encode_all(frames, palette, tol=MERGE_TOL)
        print(f"    encoded    : {total_kb:.1f} KB  (tol={MERGE_TOL})")

        # Pass 3 — thin to TARGET_FRAMES (keep highest-motion keyframes)
        if total_kb > TARGET_KB and len(frames) > TARGET_FRAMES:
            frames, delays = thin(frames, delays, target=TARGET_FRAMES)
            encoded, total_kb = encode_all(frames, palette, tol=MERGE_TOL)
            print(f"    thin→{TARGET_FRAMES:<3}  : {total_kb:.1f} KB  ({len(frames)} frames)")

        # Pass 4 — push merge tolerance
        if total_kb > TARGET_KB:
            encoded, total_kb = encode_all(frames, palette, tol=35)
            print(f"    tol=35     : {total_kb:.1f} KB")

        # Pass 5 — halve whatever frames remain
        if total_kb > TARGET_KB and len(frames) > 4:
            frames, delays = thin(frames, delays, factor=2)
            encoded, total_kb = encode_all(frames, palette, tol=35)
            print(f"    thin→{len(frames):<3}  : {total_kb:.1f} KB  ({len(frames)} frames)")

        # Pass 6 — binary search widest width (tol=35, min w=32)
        if total_kb > TARGET_KB:
            enc, kb, w = bsearch_width(frames, palette, tol=35, lo=32)
            if enc is not None:
                encoded, total_kb, final_w = enc, kb, w
                print(f"    width={w:<4}: {total_kb:.1f} KB")

        # Pass 7 — thin further + extend min width to 32 (for dense live video)
        if total_kb > TARGET_KB and len(frames) > 3:
            frames, delays = thin(frames, delays, factor=2)
            enc, kb, w = bsearch_width(frames, palette, tol=35, lo=32)
            if enc is not None:
                encoded, total_kb, final_w = enc, kb, w
                print(f"    thin→{len(frames)} w={w:<3}: {total_kb:.1f} KB")

        # Pass 8 — aggressive tol=80 for pixel-dense video content
        if total_kb > TARGET_KB:
            enc, kb, w = bsearch_width(frames, palette, tol=80, lo=32)
            if enc is not None:
                encoded, total_kb, final_w = enc, kb, w
                print(f"    tol=80 w={w:<3}: {total_kb:.1f} KB")

        status = "✅" if total_kb <= TARGET_KB else "⚠️ "
        if total_kb > TARGET_KB:
            print(f"    {status} {total_kb:.1f} KB still exceeds {TARGET_KB} KB — lower W_GIF or PALETTE_SIZE")

        # Compute fixed canvas dimensions so gifDraw.lua never resizes between frames
        src_w0, src_h0 = frames[0].size
        gif_h = max(1, int(round(src_h0 * final_w / src_w0)))

        # Write loader
        base = os.path.splitext(name)[0]
        out_lua = os.path.join(script_dir, base + "_loader.lua")
        pal_lua = ", ".join(f"{v/255:.4f}" for color in palette for v in color)
        with open(out_lua, "w", encoding="utf-8") as lf:
            lf.write("-- Auto-generated by convert_gif.py\n")
            lf.write("local G = (args and args._G) or _G\n")
            lf.write(f"G.gifCanvasW = {final_w}\n")
            lf.write(f"G.gifCanvasH = {gif_h}\n")
            lf.write(f"G.gifPalSz = {PALETTE_SIZE}\n")
            lf.write(f"G.gifPalette = {{{pal_lua}}}\n")
            lf.write("G.gifFrames = {\n")
            for data in encoded:
                lf.write(f'  "{data}",\n')
            lf.write("}\n")
            lf.write(f"G.gifDelays = {{ {', '.join(str(d) for d in delays)} }}\n")

        print(f"    {status} {total_kb:.1f} KB | {len(frames)} frames → {base}_loader.lua")

if __name__ == "__main__":
    main()
