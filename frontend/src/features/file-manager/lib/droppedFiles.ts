// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/**
 * The files a drop or a folder pick actually carries (AUD-032).
 *
 * A folder dragged from the desktop arrives in ``DataTransfer.files`` as one
 * entry with the folder's name and no bytes. Uploading that list stored a
 * 0-byte file named after the folder and none of what was inside it. The
 * contents are reached through ``webkitGetAsEntry()``, folder by folder.
 *
 * The File Manager keeps files by type, without sub-folders, so the folder
 * tree is not recreated. Flattening it has one hazard: two files with the
 * same name in different sub-folders. The store treats a second upload of a
 * name as a new version of the first, so each of those gets its folder in its
 * name ("Етаж 1 - план.pdf") and they stay two files.
 */

/** What a drop or a folder pick resolves to. */
export interface GatheredFiles {
  files: File[];
  /** Folders among what was dropped or picked; 0 for plain files. */
  folders: number;
  /** How many files were renamed with their folder because their name repeated. */
  renamed: number;
}

interface Found {
  file: File;
  /** Folder path inside what was dropped, "" for a file dropped on its own. */
  folder: string;
}

// The minimal shape of the File and Directory Entries API this needs; jsdom
// has none of it and the DOM typings name it differently across versions.
interface EntryLike {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  fullPath: string;
}
interface FileEntryLike extends EntryLike {
  file(onFile: (file: File) => void, onError?: (error: unknown) => void): void;
}
interface DirectoryEntryLike extends EntryLike {
  createReader(): {
    readEntries(onEntries: (entries: EntryLike[]) => void, onError?: (error: unknown) => void): void;
  };
}

// Files an operating system leaves in folders on its own account.
const SYSTEM_FILES = new Set(['.ds_store', 'thumbs.db', 'desktop.ini']);

function isSystemFile(name: string): boolean {
  const lower = name.toLowerCase();
  // "._name": macOS resource forks. "~$name": an open Office document's lock.
  return SYSTEM_FILES.has(lower) || lower.startsWith('._') || lower.startsWith('~$');
}

function folderOf(path: string): string {
  const parts = path.split('/').filter(Boolean);
  return parts.slice(0, -1).join('/');
}

function readFile(entry: FileEntryLike): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

async function readDirectory(entry: DirectoryEntryLike): Promise<EntryLike[]> {
  // ``readEntries`` answers in batches (100 in Chrome) until it answers none.
  const reader = entry.createReader();
  const all: EntryLike[] = [];
  for (;;) {
    const batch = await new Promise<EntryLike[]>((resolve, reject) => reader.readEntries(resolve, reject));
    if (batch.length === 0) return all;
    all.push(...batch);
  }
}

async function walk(entry: EntryLike, into: Found[]): Promise<void> {
  if (entry.isFile) {
    if (isSystemFile(entry.name)) return;
    into.push({ file: await readFile(entry as FileEntryLike), folder: folderOf(entry.fullPath) });
    return;
  }
  if (entry.isDirectory) {
    for (const child of await readDirectory(entry as DirectoryEntryLike)) {
      await walk(child, into);
    }
  }
}

/** Give a file whose name repeats in the batch its folder, so it stays its own file. */
function keepApart(found: Found[]): { files: File[]; renamed: number } {
  const seen = new Map<string, number>();
  for (const { file } of found) {
    const key = file.name.toLowerCase();
    seen.set(key, (seen.get(key) ?? 0) + 1);
  }
  let renamed = 0;
  const files = found.map(({ file, folder }) => {
    if (!folder || (seen.get(file.name.toLowerCase()) ?? 0) < 2) return file;
    renamed += 1;
    const name = `${folder.split('/').join(' - ')} - ${file.name}`;
    return new File([file], name, { type: file.type, lastModified: file.lastModified });
  });
  return { files, renamed };
}

/**
 * The files in a drop, with any dropped folder opened up.
 *
 * Reads the entries before its first ``await``: a browser empties the
 * ``DataTransfer`` once the drop handler returns.
 */
export async function filesFromDrop(transfer: DataTransfer): Promise<GatheredFiles> {
  const items = Array.from(transfer.items ?? []).filter((item) => item.kind === 'file');
  const entries = items.map((item) => {
    const getEntry = (item as { webkitGetAsEntry?: () => EntryLike | null }).webkitGetAsEntry;
    return getEntry ? getEntry.call(item) : null;
  });

  if (entries.length === 0 || entries.some((entry) => entry === null)) {
    // No entry API: all a drop offers is its file list. A browser without the
    // API cannot drop a folder either, so nothing is lost.
    const files = Array.from(transfer.files ?? []).filter((file) => !isSystemFile(file.name));
    return { files, folders: 0, renamed: 0 };
  }

  const found: Found[] = [];
  for (const entry of entries as EntryLike[]) {
    await walk(entry, found);
  }
  return { ...keepApart(found), folders: entries.filter((entry) => entry?.isDirectory).length };
}

/** The files a folder picker (``<input webkitdirectory>``) chose. */
export function filesFromFolderPicker(list: FileList | File[]): GatheredFiles {
  const all = Array.from(list);
  const found: Found[] = all
    .filter((file) => !isSystemFile(file.name))
    .map((file) => ({ file, folder: folderOf(file.webkitRelativePath || file.name) }));
  const tops = new Set(
    all.map((file) => (file.webkitRelativePath || '').split('/')[0]).filter((top): top is string => Boolean(top)),
  );
  return { ...keepApart(found), folders: tops.size };
}
