# trp-gif-creator

Play animated GIFs inside **World of Warcraft** using [TRP3: Extended](https://www.curseforge.com/wow/addons/total-rp-3-extended) item scripts — no addon required for viewers.

Each GIF frame is encoded into compact base62 run-length data. A shared global palette keeps colors consistent across frames. In-game, a `C_Timer` loop swaps frames at the original timing to recreate the animation.

| Source GIF | In-game result |
|:---:|:---:|
| ![source](excited-rachel-is-jumping-for-joy-friends-usagif.gif) | ![in-game](result-in-game.gif) |

---

## How it works

```
your_video.mov / .mp4                    your_animation.gif
        ↓                                        ↓
  mov-to-gif.py          ──────────────→   convert-gif.py
  (optional step)                                ↓
                                    your_animation_loader.lua
                                                 ↓
                                         gif-draw.lua (in WoW)
                                         animates the frames
```

**Step 1 (optional)** — `mov-to-gif.py` converts `.mov` / `.mp4` videos to `.gif`.  
**Step 2** — `convert-gif.py` encodes the `.gif` into a TRP3 loader script.  
**Step 3** — Paste `gif-draw.lua` and the generated loader into TRP3 Extended item scripts.

---

## Requirements

- Python 3.8+
- [Pillow](https://pillow.readthedocs.io/) — `pip install Pillow`
- [OpenCV](https://pypi.org/project/opencv-python/) — `pip install opencv-python` *(Step 1 only)*
- [rembg](https://github.com/danielgatis/rembg) — `pip install "rembg[cpu]"` *(optional, background removal)*
- World of Warcraft with the [TRP3: Extended](https://www.curseforge.com/wow/addons/total-rp-3-extended) addon

---

## Usage

### Step 1 — Convert video to GIF (optional)

Drop a `.mov` or `.mp4` file into the folder and run:

```bash
python mov-to-gif.py
```

Tweak these knobs at the top of the file:

| Setting | Default | Description |
|---------|---------|-------------|
| `OUTPUT_FPS` | `12` | Frames per second sampled from the video |
| `REMOVE_BG` | `False` | Cut background with neural net (requires rembg) |
| `BG_COLOR` | `(255,255,255)` | Composite subject onto this color; `None` = keep transparent |
| `CROP_PAD` | `12` | Padding in pixels around subject after crop |

### Step 2 — Encode GIF for WoW

Drop a `.gif` file into the folder and run:

```bash
python convert-gif.py
```

This generates `your_animation_loader.lua` in the same folder.

Tweak these knobs at the top of the file:

| Setting | Default | Description |
|---------|---------|-------------|
| `W_GIF` | `130` | Canvas width in pixels |
| `MERGE_TOL` | `4` | Color merge tolerance per frame — higher = fewer segments |
| `PALETTE_SIZE` | `64` | Colors in the shared global palette |
| `TARGET_KB` | `210` | Total size budget across all frames |
| `TARGET_FRAMES` | `22` | Max frames to keep |
| `DIFF_THRESH` | `6.0` | Threshold to deduplicate near-identical frames |
| `REMOVE_BG` | `False` | Remove background from each frame (requires rembg) |

The script automatically runs up to **8 optimization passes** to fit within `TARGET_KB`:

1. Deduplicate near-identical frames  
2. Encode at default quality  
3. Thin to `TARGET_FRAMES` (keeps highest-motion keyframes)  
4. Raise merge tolerance to 35  
5. Halve remaining frames  
6. Binary-search for widest width that fits budget  
7. Thin again + retry width search  
8. Aggressive tolerance (80) for dense live video

### Step 3 — Set up TRP3 Extended scripts

In-game, create a TRP3 Extended **item** with two **Script** actions:

**Script 1 — Loader** (run first):
- Paste the full contents of `your_animation_loader.lua`

**Script 2 — Draw** (run second):
- Paste the full contents of `gif-draw.lua`

Trigger both scripts in order (e.g. a single button running Script 1 then Script 2). The animation plays in a draggable, closable window centered on screen. Click × to stop and close.

---

## Tips

- **Fewer frames = smoother experience** — WoW's `C_Timer` has minimum delay limits; aim for ≤ 22 frames at 80–120 ms each.
- **Lower `W_GIF`** if the encoded size is too large after all passes.
- **`REMOVE_BG = True`** works well for screen recordings with a solid background (requires rembg).
- Do **not** wrap draw calls in `pcall` — WoW's sandbox causes `CreateTexture` to return nil inside protected calls.

---

## Author

**安灼 - 金色平原**

## License

MIT
