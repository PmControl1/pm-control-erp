/**
 * The claim screen offers the Bulgarian protocol (акт обр. 19) as a PDF
 * (AUD-050), and a failed download says why instead of failing silently.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';

vi.mock('./api', () => ({
  downloadAct19Pdf: vi.fn(),
}));

import * as api from './api';
import { Act19Panel } from './Act19Panel';
import { useToastStore } from '@/stores/useToastStore';

const downloadMock = vi.mocked(api.downloadAct19Pdf);

describe('Act19Panel', () => {
  beforeEach(() => {
    downloadMock.mockReset();
    useToastStore.setState({ toasts: [] });
  });

  it('downloads the protocol for this claim', async () => {
    downloadMock.mockResolvedValue();
    render(<Act19Panel claimId="claim-1" claimNumber="PC-0002" />);
    fireEvent.click(screen.getByTestId('act19-download-pdf'));
    await waitFor(() => expect(downloadMock).toHaveBeenCalledWith('claim-1', 'PC-0002'));
    expect(screen.getByText('Protocol for works carried out (Act 19)')).toBeInTheDocument();
  });

  it('says why a download failed', async () => {
    downloadMock.mockRejectedValue(new Error('Claim not found'));
    render(<Act19Panel claimId="claim-1" />);
    fireEvent.click(screen.getByTestId('act19-download-pdf'));
    await waitFor(() =>
      expect(useToastStore.getState().toasts.map((t) => t.title)).toContain('Claim not found'),
    );
  });
});
