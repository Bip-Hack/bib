import type { TeachSession, TeachStep, TeachStepWire } from './types';

/**
 * Normalise a Teach payload from the engine (ws `status` events or `/api/command` results).
 * Returns `undefined` when the payload says nothing about teach, `null` when it clears it.
 */
export function parseTeachSession(fields: {
  teach_goal?: string | null;
  teach_active_step?: number | null;
  teach_steps?: TeachStepWire[] | null;
}): TeachSession | null | undefined {
  if (!('teach_steps' in fields) && !('teach_goal' in fields)) return undefined;
  const raw = Array.isArray(fields.teach_steps) ? fields.teach_steps : [];
  if (raw.length === 0) return null;

  const activeFromWire =
    typeof fields.teach_active_step === 'number' && Number.isFinite(fields.teach_active_step)
      ? Math.max(0, Math.round(fields.teach_active_step))
      : null;

  const steps: TeachStep[] = raw.map((item, index) => {
    const title = (item.title ?? item.target_label ?? `Step ${index + 1}`).toString().trim();
    const instruction = (item.instruction ?? '').toString().trim();
    let status: TeachStep['status'];
    if (item.status === 'completed' || item.status === 'active' || item.status === 'upcoming') {
      status = item.status;
    } else if (activeFromWire !== null) {
      status = index < activeFromWire ? 'completed' : index === activeFromWire ? 'active' : 'upcoming';
    } else {
      status = index === 0 ? 'active' : 'upcoming';
    }
    return {
      step: typeof item.step === 'number' ? item.step : index + 1,
      title,
      instruction: instruction === title ? '' : instruction,
      status,
    };
  });

  const activeIndex = steps.findIndex((s) => s.status === 'active');
  return {
    goal: (fields.teach_goal ?? '').toString().trim(),
    activeStep: activeIndex >= 0 ? activeIndex : activeFromWire ?? 0,
    steps,
  };
}
