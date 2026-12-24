from PIL import Image
import os
src = os.path.join(os.path.dirname(__file__), '..', 'image', 'Designer.png')
dst = os.path.join(os.path.dirname(__file__), '..', 'image', 'Designer.ico')
img = Image.open(src)
# save multi-size ICO
img.save(dst, sizes=[(256,256),(128,128),(64,64),(48,48),(32,32),(16,16)])
print('Saved', dst)
