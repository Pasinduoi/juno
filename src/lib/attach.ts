import type { ChatFile, Message } from "./types";

/** Pictures and files together, in one message. */
export const MOST_ATTACHED = 8;
/** The model sees no more detail than this, and every picture goes along with each question. */
const LONGEST_SIDE = 2048;

/** Something added to the message that is being written. Without a picture or file it is still being read. */
export interface Staged { key: string; name: string; picture?: string; file?: ChatFile }

export const staging = (s: Staged) => !s.picture && !s.file;

// Chats from before one message could hold several have `image` and `file`.
export const picturesOf = (m: Message): string[] => m.images ?? (m.image ? [m.image] : []);
export const filesOf = (m: Message): ChatFile[] => m.files ?? (m.file ? [m.file] : []);

/** "3 pages", "2 sheets", or nothing for a file without either. */
export function sizeOf({ pages, unit = "page" }: ChatFile): string {
  return unit === "part" ? "" : `${pages} ${unit}${pages === 1 ? "" : "s"}`;
}

const PICTURE = /\.(png|jpe?g|gif|webp|bmp|avif|heic|heif|tiff?)$/i;
export const isPicture = (file: File) => PICTURE.test(file.name) || (file.type.startsWith("image/") && !file.type.includes("svg"));

/** A picture as a data URL, in a format and size that the engine takes. */
export async function readPicture(file: File): Promise<string> {
  let picture: ImageBitmap;
  try { picture = await createImageBitmap(file); } catch { throw new Error(`Couldn't open “${file.name}”. Save it as JPG or PNG and try again.`); }
  const shrink = Math.min(1, LONGEST_SIDE / Math.max(picture.width, picture.height));
  if (shrink === 1 && file.size < 4_000_000 && /^image\/(png|jpeg)$/.test(file.type)) {
    picture.close();
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result as string);
      reader.onerror = () => reject(new Error(`Couldn't open “${file.name}”.`));
      reader.readAsDataURL(file);
    });
  }
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(picture.width * shrink));
  canvas.height = Math.max(1, Math.round(picture.height * shrink));
  const pen = canvas.getContext("2d")!;
  pen.fillStyle = "#fff"; // JPEG has no see-through parts
  pen.fillRect(0, 0, canvas.width, canvas.height);
  pen.drawImage(picture, 0, 0, canvas.width, canvas.height);
  picture.close();
  return canvas.toDataURL("image/jpeg", 0.92);
}
