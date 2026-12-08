/** AUD-085: the file manager offered "Manage access" on every folder kind,
 *  but the server enforces folder access for documents only. A grant on
 *  photos, sheets or BIM models was stored and listed while restricting
 *  nothing, so an owner who restricted their photos had restricted nothing.
 *  The button is now offered on the documents folder alone. */
import { describe, expect, it, vi } from 'vitest';
import { fireEvent, render, screen } from '@testing-library/react';
import { FolderCardGrid } from '../FolderCardGrid';
import type { FileTreeNode } from '../../types';

vi.mock('react-i18next', () => ({
  useTranslation: () => ({ t: (key: string, opts?: { defaultValue?: string }) => opts?.defaultValue ?? key }),
}));

const node = (id: string): FileTreeNode => ({
  id,
  label: id,
  kind: 'category',
  file_count: 1,
  total_bytes: 10,
  physical_path: null,
  storage_backend: 'local',
  children: [],
});

describe('Manage access on the folder cards', () => {
  it('is offered on the documents folder and nowhere else', () => {
    const onManageAccess = vi.fn();
    render(
      <FolderCardGrid
        nodes={[node('document'), node('photo'), node('bim_model')]}
        onOpenCategory={vi.fn()}
        onUpload={vi.fn()}
        onManageAccess={onManageAccess}
        canManageAccess
      />,
    );

    const buttons = screen.getAllByRole('button', { name: /manage access/i });
    expect(buttons).toHaveLength(1);
    fireEvent.click(buttons[0]!);
    expect(onManageAccess).toHaveBeenCalledWith('document');
  });
});
