#!/usr/bin/env python3
"""BL-08: substitui o ícone genérico do launcher Android gerado pelo
`dx build`/`dx bundle` (dioxus-cli 0.7.10 ignora `[bundle].icon` e
`[android].icon` para Android — escreve sempre o mesmo ícone de exemplo
embutido no próprio binário do dx-cli, não há campo de config que mude
isso nesta versão). Roda DEPOIS de `dx build --platform android` (que
gera `target/dx/<bin>/<debug|release>/android/app/app/src/main/res/`) e
ANTES de empacotar o APK/AAB final — ver scripts/patch_launcher_icon.sh.

Gera o ícone legado (mipmap-*/ic_launcher.webp, usado em API < 26) e o
ícone adaptativo (API 26+: background + foreground em drawable-v24,
substituindo os vetores de exemplo por bitmaps).

Requer Pillow (`pip install pillow` ou `uv pip install pillow`)."""
import sys
from pathlib import Path

from PIL import Image

LEGACY_SIZES = {
    "mipmap-mdpi": 48,
    "mipmap-hdpi": 72,
    "mipmap-xhdpi": 96,
    "mipmap-xxhdpi": 144,
    "mipmap-xxxhdpi": 192,
}

# Ícone adaptativo: tela de 108dp, mas só os 72dp centrais (safe zone) ficam
# visíveis depois da máscara do sistema — por isso o mascote ocupa só ~66%
# do canvas, com margem transparente ao redor (senão o sistema corta as
# bordas da imagem).
ADAPTIVE_CANVAS = 432
ADAPTIVE_FOREGROUND_SCALE = 0.66


def main() -> None:
    if len(sys.argv) != 3:
        print("uso: generate_launcher_icon.py <fonte.png quadrada> <res_dir>", file=sys.stderr)
        raise SystemExit(1)

    source_path, res_dir = Path(sys.argv[1]), Path(sys.argv[2])
    source = Image.open(source_path).convert("RGBA")
    if source.width != source.height:
        raise SystemExit(f"{source_path} precisa ser quadrada (é {source.width}x{source.height}).")

    for folder, size in LEGACY_SIZES.items():
        out_dir = res_dir / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        resized = source.resize((size, size), Image.LANCZOS)
        resized.save(out_dir / "ic_launcher.webp", "WEBP")

    foreground_size = int(ADAPTIVE_CANVAS * ADAPTIVE_FOREGROUND_SCALE)
    foreground_icon = source.resize((foreground_size, foreground_size), Image.LANCZOS)
    foreground_canvas = Image.new("RGBA", (ADAPTIVE_CANVAS, ADAPTIVE_CANVAS), (0, 0, 0, 0))
    offset = (ADAPTIVE_CANVAS - foreground_size) // 2
    foreground_canvas.paste(foreground_icon, (offset, offset), foreground_icon)

    foreground_dir = res_dir / "drawable-v24"
    foreground_dir.mkdir(parents=True, exist_ok=True)
    old_vector = foreground_dir / "ic_launcher_foreground.xml"
    if old_vector.exists():
        old_vector.unlink()
    foreground_canvas.save(foreground_dir / "ic_launcher_foreground.png", "PNG")

    background_dir = res_dir / "drawable"
    background_dir.mkdir(parents=True, exist_ok=True)
    old_background_vector = background_dir / "ic_launcher_background.xml"
    if old_background_vector.exists():
        old_background_vector.unlink()
    # #04110f: mesmo fundo escuro usado no app (ver packages/app-ui/assets/main.css).
    background = Image.new("RGBA", (ADAPTIVE_CANVAS, ADAPTIVE_CANVAS), (4, 17, 15, 255))
    background.save(background_dir / "ic_launcher_background.png", "PNG")

    print(f"Ícone do launcher substituído em {res_dir}")


if __name__ == "__main__":
    main()
