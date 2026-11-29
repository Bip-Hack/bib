// The session log: what you asked and what BIP said back. Pure helpers (tested in
// tests/conversation.test.ts) plus the hook that listens to the engine.

import { useCallback, useEffect, useRef, useState } from 'react';
import type { PlovEngineSnapshot } from './usePlovEngine';

export type TurnTone = 'plain' | 'done' | 'approval' | 'danger' | 'error';

export interface Turn {
  id: number;
  who: 'you' | 'bip';
  text: string;
  tone: TurnTone;
  at: number;
}

export const MAX_TURNS = 40;

/** Transient engine lines that are progress, not answers. */
const TRANSIENT_ACTIONS = new Set(['TRANSCRIBING', 'LISTENING', 'VOICE STREAM']);

export function appendTurn(turns: Turn[], turn: Omit<Turn, 'id'>, max = MAX_TURNS): Turn[] {
  const text = turn.text.trim();
  if (!text) return turns;
  const last = turns[turns.length - 1];
  if (last && last.who === turn.who && last.text === text) return turns;
  const id = (last?.id ?? 0) + 1;
  return [...turns, { ...turn, text, id }].slice(-max);
}

/** Everything before the most recent question: the part that scrolls away. */
export function earlierTurns(turns: Turn[]): Turn[] {
  for (let i = turns.length - 1; i >= 0; i -= 1) {
    if (turns[i].who === 'you') return turns.slice(0, i);
  }
  return turns;
}

export function latestQuestion(turns: Turn[]): Turn | null {
  for (let i = turns.length - 1; i >= 0; i -= 1) {
    if (turns[i].who === 'you') return turns[i];
  }
  return null;
}

export function toneFor(snapshot: {
  action: string;
  beamMode: string;
  hasPendingApproval: boolean;
  hasPendingConfirmation: boolean;
}): TurnTone {
  if (snapshot.hasPendingConfirmation) return 'danger';
  if (snapshot.action === 'ERROR') return 'error';
  if (snapshot.hasPendingApproval) return 'approval';
  if (snapshot.beamMode === 'done') return 'done';
  return 'plain';
}

export interface Conversation {
  turns: Turn[];
  /** Send a typed question and log it. */
  ask: (prompt: string) => void;
  /** Mark that BIP owes an answer (approve, 2FA verify) so its reply is logged. */
  expectReply: () => void;
  clear: () => void;
}

export function useConversation(engine: PlovEngineSnapshot): Conversation {
  const [turns, setTurns] = useState<Turn[]>([]);
  const awaiting = useRef(false);
  const wasListening = useRef(false);

  const push = useCallback((turn: Omit<Turn, 'id' | 'at'>) => {
    setTurns((prev) => appendTurn(prev, { ...turn, at: Date.now() }));
  }, []);

  const { sendCommand } = engine;
  const ask = useCallback(
    (prompt: string) => {
      const text = prompt.trim();
      if (!text) return;
      push({ who: 'you', text, tone: 'plain' });
      awaiting.current = true;
      void sendCommand(text);
    },
    [push, sendCommand],
  );

  // Voice turns: when the mic closes with a transcript, that's the question.
  useEffect(() => {
    if (wasListening.current && !engine.voiceListening && engine.voiceTranscript.trim()) {
      push({ who: 'you', text: engine.voiceTranscript, tone: 'plain' });
      awaiting.current = true;
    }
    wasListening.current = engine.voiceListening;
  }, [engine.voiceListening, engine.voiceTranscript, push]);

  // BIP's reply: the line it settles on once it stops working.
  useEffect(() => {
    if (!awaiting.current) return;
    if (engine.busy || engine.submitting || engine.voiceListening) return;
    if (TRANSIENT_ACTIONS.has(engine.action)) return;
    awaiting.current = false;
    push({
      who: 'bip',
      text: engine.speech,
      tone: toneFor({
        action: engine.action,
        beamMode: engine.beamMode,
        hasPendingApproval: engine.pendingApproval !== null,
        hasPendingConfirmation: engine.pendingConfirmation !== null,
      }),
    });
  }, [
    engine.action,
    engine.beamMode,
    engine.busy,
    engine.pendingApproval,
    engine.pendingConfirmation,
    engine.speech,
    engine.submitting,
    engine.voiceListening,
    push,
  ]);

  const expectReply = useCallback(() => {
    awaiting.current = true;
  }, []);
  const clear = useCallback(() => setTurns([]), []);

  return { turns, ask, expectReply, clear };
}
