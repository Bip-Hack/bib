import type { PendingConfirmation } from './types';

/** Public preview code: it only ever releases the offline simulation's own hold. */
export const OFFLINE_DEMO_2FA_PIN = '281126';
export const LOCAL_PREVIEW_2FA_PREFIX = 'local-vonage-';
export const ENGINE_OFF_HOLD_MESSAGE = 'The engine is off, so BIP can’t check a code. This stays blocked.';

/**
 * True only when the preview code may release this hold locally: the hold came from the
 * offline simulation (never from the engine) and the code session was created locally.
 * Every other hold needs the engine's own `POST /api/2fa/verify` verdict.
 */
export function previewCodeReleases(
  pending: PendingConfirmation | null | undefined,
  requestId: string,
  code: string,
): boolean {
  return Boolean(pending?.preview) && requestId.startsWith(LOCAL_PREVIEW_2FA_PREFIX) && code === OFFLINE_DEMO_2FA_PIN;
}
