#!/usr/bin/env python3
"""Render a Found on Feed post from a spec, write an overview sheet and print OK/WARN checks.

Usage: python3 render.py SPEC.json OUT_POST_DIR
SPEC: {"id":"021","title":"...","type":"personal|discovery|interactive|video",
       "caption":"...", "slides":[{"image":"/path/src.png","text":"optional serif overlay","sub":"optional small line",
       "position":"top|middle"}], "sources":["https://..."]}
Price-card slide (discovery/interactive): {"product":{"name":"...","price":"£24.99","store":"Amazon UK",
       "url":"https://www.amazon.co.uk/dp/...","checked":"2026-12-18","screenshot":"/path/optional.png"}}
  Renders a real screenshot or product photo of THAT listing on top (never an AI image as the product), and a card
  with the name, price, "Amazon UK · price checked 18 Dec" and "save this for later". No screenshot = text card only.
Personal posts must have no overlay text. Output: OUT_POST_DIR/Final slides/NN.jpg, overview.jpg, CAPTION.md.
Exit code 0 even with WARN lines; the caller fixes every WARN and re-runs until none remain."""
import json, sys, os, hashlib
from PIL import Image, ImageDraw, ImageFont, ImageFilter
W, H = 1080, 1920
SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
IVORY, INK = (241, 235, 227), (32, 31, 32)
SAFE_TOP, SAFE_BOTTOM, SAFE_SIDE = 150, 1920 - 420, 90   # keep text clear of TikTok's UI

def cover(im):
    im = im.convert("RGB"); r = max(W / im.width, H / im.height)
    im = im.resize((round(im.width * r), round(im.height * r)), Image.LANCZOS)
    l, t = (im.width - W) // 2, (im.height - H) // 2
    return im.crop((l, t, l + W, t + H))

def wrap(d, text, font, maxw):
    lines, cur = [], ""
    for w in text.split():
        t = (cur + " " + w).strip()
        if d.textlength(t, font=font) <= maxw: cur = t
        else: lines.append(cur); cur = w
    if cur: lines.append(cur)
    return lines

def overlay(im, text, sub, pos, warns, n):
    d = ImageDraw.Draw(im)
    size = 92
    while size >= 56:
        f = ImageFont.truetype(SERIF, size); lines = wrap(d, text, f, W - 2 * SAFE_SIDE)
        if len(lines) <= 4: break
        size -= 6
    else: warns.append(f"WARN slide {n}: overlay text too long to fit in 4 lines")
    lh = int(size * 1.18); block = lh * len(lines) + (70 if sub else 0)
    y = SAFE_TOP + 60 if pos == "top" else (H - block) // 2
    if y + block > SAFE_BOTTOM: warns.append(f"WARN slide {n}: text runs into TikTok's caption area")
    # soft shade behind text for legibility
    shade = Image.new("L", (W, block + 120), 0); ImageDraw.Draw(shade).rectangle([0, 0, W, block + 120], fill=110)
    shade = shade.filter(ImageFilter.GaussianBlur(50))
    im.paste((20, 16, 14), (0, max(0, y - 60)), shade)
    for i, l in enumerate(lines):
        d.text((W // 2, y + i * lh), l, font=f, fill=IVORY, anchor="mt")
    if sub:
        d.text((W // 2, y + lh * len(lines) + 24), sub, font=ImageFont.truetype(SANS, 38), fill=IVORY, anchor="mt")

def price_card(p, warns, n):
    im = Image.new("RGB", (W, H), IVORY); d = ImageDraw.Draw(im)
    for k in ("name", "price", "url", "checked"):
        if not p.get(k): warns.append(f"WARN slide {n}: price card missing '{k}' (prices must be real and checked)")
    top = SAFE_TOP + 40
    if p.get("screenshot"):
        sc = Image.open(p["screenshot"]).convert("RGB"); maxw, maxh = W - 2 * SAFE_SIDE, 700
        r = min(maxw / sc.width, maxh / sc.height); sc = sc.resize((round(sc.width * r), round(sc.height * r)), Image.LANCZOS)
        if min(sc.size) < 300: warns.append(f"WARN slide {n}: screenshot too small, will look soft")
        im.paste(sc, ((W - sc.width) // 2, top)); top += sc.height + 60
    else:
        top = 560
    sans = lambda z: ImageFont.truetype(SANS, z); serif = lambda z: ImageFont.truetype(SERIF, z)
    lines = wrap(d, p.get("name", ""), serif(60), W - 2 * SAFE_SIDE)[:3]
    for l in lines: d.text((W // 2, top), l, font=serif(60), fill=INK, anchor="mt"); top += 74
    top += 20; d.text((W // 2, top), p.get("price", ""), font=serif(130), fill=(112, 43, 57), anchor="mt"); top += 170
    try:
        import datetime; dt = datetime.date.fromisoformat(p.get("checked", "")); when = f"{dt.day} {dt.strftime('%b')}"
    except Exception: when = p.get("checked", "?")
    d.text((W // 2, top), f"{p.get('store', 'Amazon UK')}  ·  price checked {when}", font=sans(36), fill=(73, 51, 44), anchor="mt"); top += 80
    d.text((W // 2, top), "save this for later", font=sans(40), fill=INK, anchor="mt"); top += 60
    if top > SAFE_BOTTOM: warns.append(f"WARN slide {n}: price card runs into TikTok's caption area; shorten the name or use a smaller screenshot")
    return im

def main(spec_path, out):
    s = json.load(open(spec_path, encoding="utf-8")); warns, oks = [], []
    os.makedirs(os.path.join(out, "Final slides"), exist_ok=True)
    slides, hashes = [], set()
    if not 3 <= len(s["slides"]) <= 10: warns.append(f"WARN {len(s['slides'])} slides; use 3 to 10")
    for n, sl in enumerate(s["slides"], 1):
        if sl.get("product"):
            if s["type"] == "personal": warns.append(f"WARN slide {n}: no price cards on personal posts")
            im = price_card(sl["product"], warns, n)
            s.setdefault("sources", []).append(sl["product"].get("url", "")) if sl["product"].get("url") else None
            p = os.path.join(out, "Final slides", f"{n:02d}.jpg"); im.save(p, quality=92); slides.append(im); continue
        src = Image.open(sl["image"])
        if min(src.size) < 700: warns.append(f"WARN slide {n}: source only {src.size[0]}x{src.size[1]}, will look soft")
        im = cover(src)
        h = hashlib.md5(im.resize((32, 32)).tobytes()).hexdigest()
        if h in hashes: warns.append(f"WARN slide {n}: duplicate of an earlier slide")
        hashes.add(h)
        if sl.get("text"):
            if s["type"] == "personal": warns.append(f"WARN slide {n}: personal posts are text-free")
            overlay(im, sl["text"], sl.get("sub"), sl.get("position", "middle"), warns, n)
        p = os.path.join(out, "Final slides", f"{n:02d}.jpg"); im.save(p, quality=92)
        if os.path.getsize(p) > 20 * 1024 * 1024: warns.append(f"WARN slide {n}: over 20 MB")
        slides.append(im)
    cap = s.get("caption", "").strip()
    first = cap.split("\n")[0] if cap else ""
    if not cap: warns.append("WARN caption is empty (personal posts: use the title)")
    if len(first) > 90: warns.append("WARN first caption line over 90 characters (TikTok title limit)")
    if len(cap) > 4000: warns.append("WARN caption over 4000 characters")
    tags = [w for w in cap.split() if w.startswith("#")]
    if len(tags) > 5: warns.append(f"WARN {len(tags)} hashtags; keep to 5 or fewer")
    if s["type"] in ("discovery", "interactive") and "£" in json.dumps(s, ensure_ascii=False) and not s.get("sources"):
        warns.append("WARN prices shown but no sources listed")
    if s["type"] != "personal" and not any(sl.get("text") or sl.get("product") for sl in s["slides"]):
        warns.append("WARN discovery post has no text on any slide; add a cover line")
    open(os.path.join(out, "CAPTION.md"), "w", encoding="utf-8").write(
        cap + "\n\nPublishing note: enable the TikTok AI-generated content label (realistic generated content). No affiliate links.\n")
    tw = 270; th = tw * 16 // 9; cols = min(5, len(slides)); rows = (len(slides) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + 20) + 20, rows * (th + 20) + 20), IVORY)
    for i, im in enumerate(slides):
        sheet.paste(im.resize((tw, th)), (20 + (i % cols) * (tw + 20), 20 + (i // cols) * (th + 20)))
    sheet.save(os.path.join(out, "overview.jpg"), quality=85)
    oks.append(f"OK {len(slides)} slides rendered at {W}x{H}"); oks.append("OK overview.jpg written")
    for l in oks + warns: print(l)
    print("RESULT", "WARN" if warns else "OK")

if __name__ == "__main__":
    if len(sys.argv) != 3: sys.exit(__doc__)
    main(*sys.argv[1:])
