from PIL import Image, ImageDraw, ImageFont
import os
os.makedirs(os.path.join(os.path.dirname(__file__), '..', 'image'), exist_ok=True)
out = os.path.join(os.path.dirname(__file__), '..', 'image', 'IDC.ico')
# Create base images for multiple sizes
sizes = [256, 128, 64, 48, 32, 16]
images = []
for s in sizes:
    img = Image.new('RGBA', (s, s), (28, 116, 232, 255))
    draw = ImageDraw.Draw(img)
    # Draw a white rounded rectangle inset
    inset = max(2, s//12)
    draw.rounded_rectangle([inset, inset, s-inset-1, s-inset-1], radius=max(2, s//8), fill=(255,255,255,255))
    # Draw "IDC" centered
    try:
        # use a truetype font if available
        fnt = ImageFont.truetype("arial.ttf", max(10, s//4))
    except Exception:
        fnt = ImageFont.load_default()
    # compute text size in a robust way
    try:
        bbox = draw.textbbox((0,0), "IDC", font=fnt)
        w = bbox[2] - bbox[0]
        h = bbox[3] - bbox[1]
    except Exception:
        try:
            w, h = draw.textsize("IDC", font=fnt)
        except Exception:
            # fallback approximate
            w = h = max(10, s//3)
    draw.text(((s-w)/2, (s-h)/2), "IDC", font=fnt, fill=(28,116,232,255))
    images.append(img)
# save as multi-size ICO
images[0].save(out, format='ICO', sizes=[(s,s) for s in sizes])
print('Saved', out)
