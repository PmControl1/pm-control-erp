// DDC-CWICR-OE: DataDrivenConstruction · OpenConstructionERP
// Copyright (c) 2026 Artem Boiko / DataDrivenConstruction
/** The upload queue says when uploads failed, and why, in full (AUD-034).
 *
 *  Failures were never counted: a batch in which every upload failed was
 *  headed with a green "All tasks complete". Each refusal was cut to one line
 *  with no tooltip, and a waiting upload drew nothing, so neither "waiting to
 *  upload" nor the server's "wait 30 s" was ever seen.
 */

import { describe, it, expect, beforeEach } from 'vitest';
import { render, screen, cleanup } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';

import { FloatingQueuePanel } from '../FloatingQueuePanel';
import { useUploadQueueStore, type QueueTask } from '@/stores/useUploadQueueStore';

const REFUSAL =
  "The server refused the file. File type '.exe' is not allowed for security reasons, and nothing of it was stored.";

function task(id: string, status: QueueTask['status'], extra: Partial<QueueTask> = {}): QueueTask {
  return { id, type: 'file_upload', filename: `${id}.pdf`, status, progress: 0, ...extra } as QueueTask;
}

function show(tasks: QueueTask[]) {
  useUploadQueueStore.setState({ tasks });
  render(
    <MemoryRouter>
      <FloatingQueuePanel />
    </MemoryRouter>,
  );
}

beforeEach(() => cleanup());

describe('the upload queue panel', () => {
  it('does not call a batch that failed whole complete', () => {
    show([task('a', 'error', { error: REFUSAL }), task('b', 'error', { error: REFUSAL })]);

    expect(screen.getByTestId('queue-title')).toHaveTextContent('2 of 2 failed');
    expect(screen.queryByText('All tasks complete')).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Clear' })).toBeInTheDocument();
  });

  it('counts the failures in a mixed batch', () => {
    show([task('a', 'completed'), task('b', 'error', { error: REFUSAL }), task('c', 'completed')]);

    expect(screen.getByTestId('queue-title')).toHaveTextContent('1 of 3 failed');
  });

  it('shows a refusal in full, with its text on hover too', () => {
    show([task('a', 'error', { error: REFUSAL })]);

    const message = screen.getByText(REFUSAL);
    expect(message).not.toHaveClass('truncate');
    expect(message).toHaveAttribute('title', REFUSAL);
  });

  it('shows what a waiting upload is waiting for', () => {
    show([
      task('a', 'processing', { message: 'Uploading…' }),
      task('b', 'queued', { message: 'The server asked to wait; sending again in 30 s' }),
    ]);

    expect(screen.getByText('The server asked to wait; sending again in 30 s')).toBeInTheDocument();
  });

  it('still says complete when everything worked', () => {
    show([task('a', 'completed'), task('b', 'completed')]);

    expect(screen.getByText('All tasks complete')).toBeInTheDocument();
  });
});
