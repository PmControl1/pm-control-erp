import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { AboutPage } from './AboutPage';
import { BRAND_NAME, BRAND_SOURCE_URL, UPSTREAM_SOURCE_URL } from '@/shared/brand';

const mode = vi.hoisted(() => ({ internal: false }));
vi.mock('@/shared/brand', async (importOriginal) => ({
  ...await importOriginal<typeof import('@/shared/brand')>(),
  get TEST_BUILD() { return mode.internal; },
}));

afterEach(cleanup);

describe('About page', () => {
  // AGPL-3.0 sections 5(d) and 13: the licence notice, the upstream credit and
  // the offer of this version's source show in every build, internal ones
  // included (AUD-002). The internal flag only hides upstream promotion.
  it.each([false, true])('always shows the licence, the credit and the source offer (internal: %s)', (internal) => {
    mode.internal = internal;
    const { container } = render(<MemoryRouter><AboutPage /></MemoryRouter>);
    expect(screen.getByRole('heading', { name: BRAND_NAME })).toBeInTheDocument();
    expect(container).toHaveTextContent('AGPL-3.0');
    expect(container).toHaveTextContent(/GNU Affero General Public License/);
    expect(container.querySelector('[data-upstream-credit]')).toHaveAttribute('href', UPSTREAM_SOURCE_URL);
    expect(container).toHaveTextContent(/modified for/i);
    expect(BRAND_SOURCE_URL).toMatch(/^https:\/\//);
    expect(container.querySelector(`a[href="${BRAND_SOURCE_URL}"]`)).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'Third-party software' })).toBeInTheDocument();
  });

  it('opens the full changelog', () => {
    mode.internal = true;
    const { container } = render(<MemoryRouter><AboutPage /></MemoryRouter>);
    expect(container.querySelector('[data-changelog-anchor]')).toBeInTheDocument();
    fireEvent.click(screen.getByRole('button', { name: 'Show full history' }));
    expect(screen.getByRole('button', { name: 'Show less' })).toBeInTheDocument();
  });
});
