// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/** What a dropped or picked folder resolves to (AUD-032). */

import { describe, it, expect } from 'vitest';
import { filesFromDrop, filesFromFolderPicker } from './droppedFiles';

type FakeEntry = {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  fullPath: string;
  file?: (ok: (f: File) => void) => void;
  createReader?: () => { readEntries: (ok: (e: FakeEntry[]) => void) => void };
};

function fileEntry(path: string, body = 'x'): FakeEntry {
  const name = path.split('/').pop()!;
  return {
    isFile: true,
    isDirectory: false,
    name,
    fullPath: path,
    file: (ok) => ok(new File([body], name, { type: name.endsWith('.pdf') ? 'application/pdf' : '' })),
  };
}

/** A folder whose reader answers two entries at a time, then none, as Chrome's does in hundreds. */
function folderEntry(path: string, children: FakeEntry[]): FakeEntry {
  return {
    isFile: false,
    isDirectory: true,
    name: path.split('/').pop()!,
    fullPath: path,
    createReader: () => {
      let at = 0;
      return {
        readEntries: (ok) => {
          const batch = children.slice(at, at + 2);
          at += batch.length;
          ok(batch);
        },
      };
    },
  };
}

/** A DataTransfer as a browser hands it over: a folder shows in ``files`` as a nameless, empty File. */
function drop(entries: FakeEntry[]): DataTransfer {
  return {
    items: entries.map((entry) => ({ kind: 'file', webkitGetAsEntry: () => entry })),
    files: entries.map((entry) => new File(entry.isDirectory ? [] : ['x'], entry.name)),
    types: ['Files'],
  } as unknown as DataTransfer;
}

const names = (files: File[]) => files.map((f) => f.name).sort();

describe('a dropped folder', () => {
  const site = folderEntry('/Обект', [
    fileEntry('/Обект/Ситуация.pdf'),
    fileEntry('/Обект/.DS_Store'),
    folderEntry('/Обект/Етаж 1', [fileEntry('/Обект/Етаж 1/План.pdf'), fileEntry('/Обект/Етаж 1/Thumbs.db')]),
    folderEntry('/Обект/Етаж 2', [fileEntry('/Обект/Етаж 2/План.pdf'), fileEntry('/Обект/Етаж 2/~$Сметка.xlsx')]),
    fileEntry('/Обект/Сметка.xlsx'),
  ]);

  it('gives the files inside it, from every sub-folder, and never the folder itself', async () => {
    const gathered = await filesFromDrop(drop([site]));

    expect(names(gathered.files)).toEqual([
      'Обект - Етаж 1 - План.pdf',
      'Обект - Етаж 2 - План.pdf',
      'Ситуация.pdf',
      'Сметка.xlsx',
    ]);
    expect(gathered.files.every((f) => f.size > 0)).toBe(true);
    expect(gathered.folders).toBe(1);
  });

  it('keeps two files of one name apart by their folders, and leaves unique names alone', async () => {
    const gathered = await filesFromDrop(drop([site]));

    expect(gathered.renamed).toBe(2);
    const plan = gathered.files.find((f) => f.name.endsWith('Етаж 1 - План.pdf'))!;
    expect(plan.type).toBe('application/pdf');
  });

  it('takes a folder and loose files dropped together', async () => {
    const gathered = await filesFromDrop(drop([fileEntry('/Писмо.pdf'), folderEntry('/Снимки', [fileEntry('/Снимки/1.jpg')])]));

    expect(names(gathered.files)).toEqual(['1.jpg', 'Писмо.pdf']);
    expect(gathered.folders).toBe(1);
  });

  it('says a folder had nothing in it', async () => {
    const gathered = await filesFromDrop(drop([folderEntry('/Празна', [fileEntry('/Празна/.DS_Store')])]));

    expect(gathered.files).toEqual([]);
    expect(gathered.folders).toBe(1);
  });
});

describe('a browser without the entry API', () => {
  it('uploads the file list as it is', async () => {
    const transfer = {
      items: [{ kind: 'file' }],
      files: [new File(['x'], 'Писмо.pdf')],
    } as unknown as DataTransfer;

    const gathered = await filesFromDrop(transfer);

    expect(names(gathered.files)).toEqual(['Писмо.pdf']);
    expect(gathered.folders).toBe(0);
  });
});

describe('a folder picker', () => {
  function picked(relativePath: string): File {
    const file = new File(['x'], relativePath.split('/').pop()!);
    Object.defineProperty(file, 'webkitRelativePath', { value: relativePath });
    return file;
  }

  it('gives the files with the same rules as a drop', () => {
    const gathered = filesFromFolderPicker([
      picked('Обект/Етаж 1/План.pdf'),
      picked('Обект/Етаж 2/План.pdf'),
      picked('Обект/Сметка.xlsx'),
      picked('Обект/desktop.ini'),
    ]);

    expect(names(gathered.files)).toEqual(['Обект - Етаж 1 - План.pdf', 'Обект - Етаж 2 - План.pdf', 'Сметка.xlsx']);
    expect(gathered.folders).toBe(1);
  });
});
