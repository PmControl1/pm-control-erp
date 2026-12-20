import { downloadWithAuth, fetchWithAuth } from '@/shared/lib/api';

/** Download a protected file under the name the server gives it. */
export async function download(url: string, fallback: string): Promise<void> {
  await downloadWithAuth(url, fallback);
}

/** Open a protected PDF in a new tab (the browser cannot send the token on a plain link). */
export async function openPdf(url: string): Promise<void> {
  const tab = window.open('', '_blank');
  const response = await fetchWithAuth(url);
  if (!response.ok) {
    tab?.close();
    throw new Error(`HTTP ${response.status}`);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  if (tab) tab.location.href = objectUrl;
  else window.open(objectUrl, '_blank');
  setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
}
