"""Prepara el avatar del agente a partir de una imagen fuente (JPG o PNG, idealmente cuadrada).

Genera en la carpeta de destino:
  avatar.jpg   recorte cuadrado de la cabeza, 256×256 (chat, barra lateral): la interfaz lo incrusta en cada tarjeta, así que
               debe pesar poco (la fuente original pesa ~1,4 MB)
  retrato.jpg  imagen completa reducida a 480×480 (portada)
El recorte se da en fracciones del lado de la imagen para que no dependa de su resolución.

Uso: python ui/preparar_avatar.py ORIGEN [DESTINO] [--recorte x0,y0,lado]
     (por defecto DESTINO = ui/assets/avatar_faro y el recorte del retrato de Faro)
"""
import sys
from pathlib import Path

from PIL import Image, ImageOps

args = [a for a in sys.argv[1:] if not a.startswith("--")]
origen = Path(args[0])
destino = Path(args[1]) if len(args) > 1 else Path(__file__).resolve().parent / "assets" / "avatar_faro"
recorte = (0.137, 0.059, 0.732)          # cabeza de Faro: x0, y0 y lado, como fracción del ancho de la imagen
for a in sys.argv[1:]:
    if a.startswith("--recorte="):
        recorte = tuple(float(x) for x in a.split("=", 1)[1].split(","))

im = ImageOps.exif_transpose(Image.open(origen)).convert("RGB")
w, h = im.size
x0, y0, lado = (int(v * w) for v in recorte)
if x0 < 0 or y0 < 0 or x0 + lado > w or y0 + lado > h:
    raise SystemExit(f"el recorte {recorte} se sale de la imagen ({w}×{h})")
destino.mkdir(parents=True, exist_ok=True)
cabeza = im.crop((x0, y0, x0 + lado, y0 + lado)).resize((256, 256), Image.LANCZOS)
cabeza.save(destino / "avatar.jpg", "JPEG", quality=88, optimize=True, progressive=True)
ImageOps.fit(im, (480, 480), Image.LANCZOS).save(destino / "retrato.jpg", "JPEG", quality=85, optimize=True, progressive=True)
for n in ("avatar.jpg", "retrato.jpg"):
    print(f"{n}: {(destino / n).stat().st_size // 1024} KB")
