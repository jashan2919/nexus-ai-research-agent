/**
 * Client-side pre-checks that mirror the API's upload validation (backend/app/rag/parsing.py and
 * services/storage.py). They give instant feedback; the server still validates every upload,
 * including the file's magic bytes, so these checks are a convenience, not a security boundary.
 */
export interface UploadRules {
  maxMb: number;
  allowed: readonly string[]; // extensions without dots, e.g. ["pdf", "docx", "txt"]
}

export function fileExtension(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

export function validateFile(file: Pick<File, "name" | "size">, rules: UploadRules): string | null {
  const ext = fileExtension(file.name);
  if (!ext || !rules.allowed.includes(ext)) {
    return `Unsupported file type${ext ? ` ".${ext}"` : ""}. Allowed: ${rules.allowed.map((a) => `.${a}`).join(", ")}.`;
  }
  if (file.size === 0) return "The file is empty.";
  if (file.size > rules.maxMb * 1024 * 1024) return `The file is larger than the ${rules.maxMb} MB limit.`;
  if (file.name.length > 255) return "The file name is too long (255 characters max).";
  return null;
}
