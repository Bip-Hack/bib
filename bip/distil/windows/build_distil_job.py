"""Write the Distil upload folder for the Windows run: job_description.json + config.yaml.

    python bip/distil/windows/build_distil_job.py

The task description is Bip's SYSTEM_PROMPT with "macOS" replaced by "Windows"; serve the
trained model with exactly that string (WINDOWS_SYSTEM_PROMPT below) as the system prompt.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
BIP = HERE.parents[1]
OUT = HERE / "distil_data"


def windows(text: str) -> str:
    return text.replace("macOS", "Windows").replace("Spotlight", "Windows Search").replace("Finder", "File Explorer")


def main() -> None:
    OUT.mkdir(exist_ok=True)
    jd = json.loads((BIP / "distil" / "job_description.json").read_text(encoding="utf-8"))
    jd["task_description"] = windows(jd["task_description"])
    for tool in jd["tools"]:
        tool["function"]["description"] = windows(tool["function"]["description"])
    jd["llm_as_a_judge_instructions"] = windows(jd["llm_as_a_judge_instructions"]).replace("cmd+", "ctrl+")
    jd["synthetic_data_generation_instructions"] = (
        windows(jd["synthetic_data_generation_instructions"])
        + " Windows 11 only: File Explorer, Settings, Notepad, Microsoft Edge, Start, taskbar, Recycle Bin;"
        " chords use ctrl/alt/shift/win, never cmd."
    )
    (OUT / "job_description.json").write_text(json.dumps(jd, indent=2, ensure_ascii=False), encoding="utf-8")

    cfg = (BIP / "distil" / "config-iter3-qwen35-2b.yaml").read_text(encoding="utf-8")
    cfg = windows(cfg).replace("train_generation_target: 1500", "train_generation_target: 256")
    (OUT / "config.yaml").write_text(cfg, encoding="utf-8")
    for name in ("train.jsonl", "test.jsonl"):
        shutil.copy(HERE / name, OUT / name)
    print("wrote", OUT, "task_description starts:", jd["task_description"][:60])


if __name__ == "__main__":
    main()
