from __future__ import annotations

import io
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from fastapi import HTTPException

from db import FOTOS_DIR

NOME_ARQUIVO_SEGURO = re.compile(r"^[a-zA-Z0-9._-]+$")


def _otimizar_jpeg_quadrado(conteudo: bytes) -> bytes:
    """Corrige rotação EXIF, recorta quadrado central 480x480 e gera JPEG leve."""
    from PIL import Image, ImageOps

    try:
        img = Image.open(io.BytesIO(conteudo))
        img = ImageOps.exif_transpose(img)
        if img.mode != "RGB":
            fundo = Image.new("RGB", img.size, (246, 232, 213))
            if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
                img_rgba = img.convert("RGBA")
                fundo.paste(img_rgba, mask=img_rgba.split()[-1])
                img = fundo
            else:
                img = img.convert("RGB")
        img = ImageOps.fit(img, (480, 480), method=Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=84, optimize=True)
        return buf.getvalue()
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail="Arquivo de imagem inválido. Envie JPG, PNG ou WEBP.",
        ) from exc


def _obter_bucket_firebase() -> Optional[Any]:
    bucket_nome = (os.getenv("FIREBASE_STORAGE_BUCKET") or "").strip()
    if not bucket_nome:
        return None
    try:
        import firebase_admin
        from firebase_admin import storage as fb_storage

        if not firebase_admin._apps:
            return None
        return fb_storage.bucket(bucket_nome)
    except Exception:
        return None


def info_storage() -> dict[str, Any]:
    bucket_nome = (os.getenv("FIREBASE_STORAGE_BUCKET") or "").strip()
    if bucket_nome and _obter_bucket_firebase() is not None:
        return {"modo": "firebase-storage", "bucket": bucket_nome}
    return {"modo": "local", "pasta": "dados/fotos_produtos"}


def salvar_foto(prefixo: str, conteudo: bytes) -> str:
    """Otimiza e salva foto no Firebase Storage (se configurado) ou na pasta local."""
    jpeg_bytes = _otimizar_jpeg_quadrado(conteudo)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    prefixo_limpo = re.sub(r"[^a-zA-Z0-9_-]+", "-", prefixo).strip("-") or "foto"
    nome_arq = f"{prefixo_limpo}_{stamp}.jpg"

    bucket = _obter_bucket_firebase()
    if bucket is not None:
        blob = bucket.blob(f"fotos_produtos/{nome_arq}")
        blob.upload_from_string(jpeg_bytes, content_type="image/jpeg")
        return f"/fotos-produtos/{nome_arq}"

    FOTOS_DIR.mkdir(parents=True, exist_ok=True)
    (FOTOS_DIR / nome_arq).write_bytes(jpeg_bytes)
    return f"/fotos-produtos/{nome_arq}"


def ler_foto(nome_arq: str) -> Optional[bytes]:
    """Lê bytes da foto a partir do Firebase Storage ou do disco local."""
    if not NOME_ARQUIVO_SEGURO.fullmatch(nome_arq or ""):
        return None

    bucket = _obter_bucket_firebase()
    if bucket is not None:
        blob = bucket.blob(f"fotos_produtos/{nome_arq}")
        if blob.exists():
            return blob.download_as_bytes()

    caminho = FOTOS_DIR / nome_arq
    if caminho.exists() and caminho.is_file():
        return caminho.read_bytes()
    return None


def remover_foto(foto_url: Optional[str]) -> None:
    if not foto_url or not foto_url.startswith("/fotos-produtos/"):
        return
    nome_arq = Path(foto_url).name
    if not NOME_ARQUIVO_SEGURO.fullmatch(nome_arq):
        return

    bucket = _obter_bucket_firebase()
    if bucket is not None:
        try:
            blob = bucket.blob(f"fotos_produtos/{nome_arq}")
            if blob.exists():
                blob.delete()
        except Exception:
            pass

    caminho = FOTOS_DIR / nome_arq
    try:
        if caminho.exists() and caminho.is_file():
            caminho.unlink()
    except OSError:
        pass
