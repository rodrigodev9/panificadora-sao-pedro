import fs from "node:fs";
import path from "node:path";

const BASE_DIR = process.cwd();
export const FOTOS_DIR = path.join(BASE_DIR, "dados", "fotos_produtos");

const NOME_ARQUIVO_SEGURO = /^[a-zA-Z0-9._-]+$/;

interface FotoMemoria {
  data: Buffer;
  contentType: string;
}

const fotosEmMemoria = new Map<string, FotoMemoria>();

export class StorageError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

function supabaseCfg(): { url: string; key: string; bucket: string } | null {
  const url = (process.env.SUPABASE_URL || "").trim().replace(/\/+$/, "");
  const key = (
    process.env.SUPABASE_SECRET_KEY ||
    process.env.SUPABASE_SERVICE_KEY ||
    process.env.SUPABASE_KEY ||
    ""
  ).trim();
  if (!url || !key) return null;
  const bucket = (process.env.SUPABASE_STORAGE_BUCKET || "fotos-produtos").trim();
  return { url, key, bucket };
}

function supabaseAuthHeaders(
  key: string,
  extra?: Record<string, string>
): Record<string, string> {
  const headers: Record<string, string> = { apikey: key };
  if (!key.startsWith("sb_") && key.split(".").length === 3) {
    headers["Authorization"] = `Bearer ${key}`;
  }
  if (extra) {
    Object.assign(headers, extra);
  }
  return headers;
}

function detectarTipoImagem(buf: Buffer, fallbackMime?: string): { ext: string; mime: string } {
  if (buf.length >= 3 && buf[0] === 0xff && buf[1] === 0xd8 && buf[2] === 0xff) {
    return { ext: "jpg", mime: "image/jpeg" };
  }
  if (
    buf.length >= 8 &&
    buf[0] === 0x89 &&
    buf[1] === 0x50 &&
    buf[2] === 0x4e &&
    buf[3] === 0x47
  ) {
    return { ext: "png", mime: "image/png" };
  }
  if (
    buf.length >= 12 &&
    buf.subarray(0, 4).toString("ascii") === "RIFF" &&
    buf.subarray(8, 12).toString("ascii") === "WEBP"
  ) {
    return { ext: "webp", mime: "image/webp" };
  }
  if (buf.length >= 6 && buf.subarray(0, 3).toString("ascii") === "GIF") {
    return { ext: "gif", mime: "image/gif" };
  }
  if (fallbackMime && fallbackMime.startsWith("image/")) {
    return { ext: "jpg", mime: fallbackMime };
  }
  throw new StorageError(400, "Arquivo de imagem inválido. Envie JPG, PNG ou WEBP.");
}

export function infoStorage(): Record<string, unknown> {
  const sb = supabaseCfg();
  if (sb) {
    return { modo: "supabase-storage", bucket: sb.bucket };
  }
  return { modo: "local", pasta: "dados/fotos_produtos" };
}

export async function salvarFoto(
  prefixo: string,
  conteudo: Buffer,
  mimeOriginal?: string
): Promise<string> {
  const { ext, mime } = detectarTipoImagem(conteudo, mimeOriginal);
  const stamp = `${Date.now()}${Math.floor(Math.random() * 1000)}`;
  const prefixoLimpo =
    prefixo.replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "") || "foto";
  const nomeArq = `${prefixoLimpo}_${stamp}.${ext}`;

  const sb = supabaseCfg();
  if (sb) {
    const resp = await fetch(
      `${sb.url}/storage/v1/object/${encodeURIComponent(sb.bucket)}/${encodeURIComponent(nomeArq)}`,
      {
        method: "POST",
        headers: supabaseAuthHeaders(sb.key, {
          "Content-Type": mime,
          "x-upsert": "true",
        }),
        body: new Uint8Array(conteudo),
      }
    );
    if (!resp.ok) {
      throw new StorageError(
        502,
        `Falha ao enviar foto ao Supabase Storage (${resp.status}).`
      );
    }
    return `/fotos-produtos/${nomeArq}`;
  }

  fotosEmMemoria.set(nomeArq, { data: conteudo, contentType: mime });
  try {
    fs.mkdirSync(FOTOS_DIR, { recursive: true });
    fs.writeFileSync(path.join(FOTOS_DIR, nomeArq), conteudo);
  } catch {
    // Fallback puramente em memória se disco não for gravável
  }
  return `/fotos-produtos/${nomeArq}`;
}

export async function lerFoto(
  nomeArq: string
): Promise<{ data: Buffer; contentType: string } | null> {
  if (!NOME_ARQUIVO_SEGURO.test(nomeArq || "")) {
    return null;
  }

  const emMem = fotosEmMemoria.get(nomeArq);
  if (emMem) {
    return emMem;
  }

  const sb = supabaseCfg();
  if (sb) {
    try {
      const resp = await fetch(
        `${sb.url}/storage/v1/object/${encodeURIComponent(sb.bucket)}/${encodeURIComponent(nomeArq)}`,
        {
          headers: supabaseAuthHeaders(sb.key),
        }
      );
      if (resp.ok) {
        const arr = Buffer.from(await resp.arrayBuffer());
        const contentType = resp.headers.get("content-type") || "image/jpeg";
        return { data: arr, contentType };
      }
    } catch {
      // Continua para fallback local
    }
  }

  const caminho = path.join(FOTOS_DIR, nomeArq);
  try {
    if (fs.existsSync(caminho) && fs.statSync(caminho).isFile()) {
      const data = fs.readFileSync(caminho);
      const ext = path.extname(nomeArq).toLowerCase();
      const contentType =
        ext === ".png"
          ? "image/png"
          : ext === ".webp"
            ? "image/webp"
            : ext === ".gif"
              ? "image/gif"
              : "image/jpeg";
      return { data, contentType };
    }
  } catch {
    // Ignora erro de leitura
  }
  return null;
}

export async function removerFoto(fotoUrl: string | null | undefined): Promise<void> {
  if (!fotoUrl || !fotoUrl.startsWith("/fotos-produtos/")) {
    return;
  }
  const nomeArq = path.basename(fotoUrl);
  if (!NOME_ARQUIVO_SEGURO.test(nomeArq)) {
    return;
  }

  fotosEmMemoria.delete(nomeArq);

  const sb = supabaseCfg();
  if (sb) {
    try {
      await fetch(
        `${sb.url}/storage/v1/object/${encodeURIComponent(sb.bucket)}/${encodeURIComponent(nomeArq)}`,
        {
          method: "DELETE",
          headers: supabaseAuthHeaders(sb.key),
        }
      );
    } catch {
      // Ignora erro ao remover no storage externo
    }
  }

  const caminho = path.join(FOTOS_DIR, nomeArq);
  try {
    if (fs.existsSync(caminho) && fs.statSync(caminho).isFile()) {
      fs.unlinkSync(caminho);
    }
  } catch {
    // Ignora erro de exclusão local
  }
}
