from __future__ import annotations

import io
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import HTTPException

from db import FOTOS_DIR

NOME_ARQUIVO_SEGURO = re.compile(r"^[a-zA-Z0-9._-]+$")
_HTTP_CLIENT: Optional[httpx.Client] = None


def _http() -> httpx.Client:
    global _HTTP_CLIENT
    if _HTTP_CLIENT is None:
        _HTTP_CLIENT = httpx.Client(timeout=20.0)
    return _HTTP_CLIENT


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


def _supabase_cfg() -> Optional[tuple[str, str, str]]:
    url = (os.getenv("SUPABASE_URL") or "").strip().rstrip("/")
    key = (
        os.getenv("SUPABASE_SECRET_KEY")
        or os.getenv("SUPABASE_SERVICE_KEY")
        or os.getenv("SUPABASE_KEY")
        or ""
    ).strip()
    if not url or not key:
        return None
    bucket = (os.getenv("SUPABASE_STORAGE_BUCKET") or "fotos-produtos").strip()
    return url, key, bucket


def _supabase_auth_headers(key: str, extra: Optional[dict[str, str]] = None) -> dict[str, str]:
    headers: dict[str, str] = {"apikey": key}
    # Chaves novas (sb_secret_...) são opacas (não-JWT) e devem ir apenas no header apikey.
    # Chaves legadas (service_role JWT) precisam também de Authorization: Bearer.
    if not key.startswith("sb_") and key.count(".") == 2:
        headers["Authorization"] = f"Bearer {key}"
    if extra:
        headers.update(extra)
    return headers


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
    sb = _supabase_cfg()
    if sb:
        return {"modo": "supabase-storage", "bucket": sb[2]}
    bucket_nome = (os.getenv("FIREBASE_STORAGE_BUCKET") or "").strip()
    if bucket_nome and _obter_bucket_firebase() is not None:
        return {"modo": "firebase-storage", "bucket": bucket_nome}
    return {"modo": "local", "pasta": "dados/fotos_produtos"}


def salvar_foto(prefixo: str, conteudo: bytes) -> str:
    """Salva foto 480x480 JPEG no Supabase Storage, Firebase Storage ou pasta local."""
    jpeg_bytes = _otimizar_jpeg_quadrado(conteudo)
    stamp = datetime.now().strftime("%Y%m%d%H%M%S%f")
    prefixo_limpo = re.sub(r"[^a-zA-Z0-9_-]+", "-", prefixo).strip("-") or "foto"
    nome_arq = f"{prefixo_limpo}_{stamp}.jpg"

    sb = _supabase_cfg()
    if sb:
        url, key, bucket = sb
        resp = _http().post(
            f"{url}/storage/v1/object/{bucket}/{nome_arq}",
            content=jpeg_bytes,
            headers=_supabase_auth_headers(
                key,
                {"Content-Type": "image/jpeg", "x-upsert": "true"},
            ),
        )
        if resp.status_code >= 400:
            raise HTTPException(
                status_code=502,
                detail=f"Falha ao enviar foto ao Supabase Storage ({resp.status_code}).",
            )
        return f"/fotos-produtos/{nome_arq}"

    bucket = _obter_bucket_firebase()
    if bucket is not None:
        blob = bucket.blob(f"fotos_produtos/{nome_arq}")
        blob.upload_from_string(jpeg_bytes, content_type="image/jpeg")
        return f"/fotos-produtos/{nome_arq}"

    FOTOS_DIR.mkdir(parents=True, exist_ok=True)
    (FOTOS_DIR / nome_arq).write_bytes(jpeg_bytes)
    return f"/fotos-produtos/{nome_arq}"


def ler_foto(nome_arq: str) -> Optional[bytes]:
    """Lê bytes da foto a partir do Supabase Storage, Firebase Storage ou disco local."""
    if not NOME_ARQUIVO_SEGURO.fullmatch(nome_arq or ""):
        return None

    sb = _supabase_cfg()
    if sb:
        url, key, bucket = sb
        resp = _http().get(
            f"{url}/storage/v1/object/{bucket}/{nome_arq}",
            headers=_supabase_auth_headers(key),
        )
        if resp.status_code == 200:
            return resp.content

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

    sb = _supabase_cfg()
    if sb:
        url, key, bucket = sb
        try:
            _http().delete(
                f"{url}/storage/v1/object/{bucket}/{nome_arq}",
                headers=_supabase_auth_headers(key),
            )
        except Exception:
            pass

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
