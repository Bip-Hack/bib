from pathlib import Path

import pytest

from core.desktop_control import EpisodicContext, detect_desktop_intent, execute_desktop_intent, move_to_trash


@pytest.mark.parametrize('phrase', ['cancel', 'Never mind!', 'no thanks', 'neither'])
@pytest.mark.asyncio
async def test_cancel_restore_choice_disarms_later_ordinal(tmp_path: Path, phrase: str) -> None:
    ledger = tmp_path / 'state' / 'ledger.json'
    ep = EpisodicContext(ledger, allowed_roots=[tmp_path])
    trash = tmp_path / '.Trash'
    for month in ('June', 'July'):
        path = tmp_path / f'report-{month}.txt'
        path.write_text(month)
        move_to_trash(path, ep, trash_dir=trash, allowed_roots=[tmp_path])

    async def turn(utterance: str):
        action = detect_desktop_intent(utterance, episodic=ep, front_app='Finder')
        assert action is not None
        return await execute_desktop_intent(action, episodic=ep, trash_dir=trash, allowed_roots=[tmp_path])

    assert (await turn('restore report from Trash'))['needs_clarification']
    assert (await turn(phrase))['ok']
    ep = EpisodicContext(ledger, allowed_roots=[tmp_path])
    assert not ep.get_active_pending_trash_choices()
    assert detect_desktop_intent('the first one', episodic=ep, front_app='Finder') is None
    assert detect_desktop_intent(phrase, episodic=ep, front_app='Finder') is None
    assert {p.name: p.read_text() for p in trash.iterdir()} == {'report-June.txt': 'June', 'report-July.txt': 'July'}
    assert not list(tmp_path.glob('report-*.txt'))
