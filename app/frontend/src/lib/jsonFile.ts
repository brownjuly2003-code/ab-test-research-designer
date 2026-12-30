export class JsonEncodingError extends SyntaxError {}

export async function readJsonText(blob: Blob): Promise<string> {
  const bytes = await blob.arrayBuffer();
  try {
    // Blob.text() drops the BOM and silently replaces malformed UTF-8.
    return new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  } catch {
    throw new JsonEncodingError("Invalid UTF-8 in JSON file");
  }
}

// Only JSON.parse needs the BOM removed. Downloads and requests keep the full file.
export function stripJsonBom(raw: string): string {
  return raw.startsWith("\uFEFF") ? raw.slice(1) : raw;
}
