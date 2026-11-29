# Third-Party Notices

BIP includes code adapted from, and packages built by, the following open-source projects.
Each is used under the MIT License, whose full text is reproduced below as the license requires.
Base models (Qwen), Whisper weights (`ggml-large-v3-turbo`), and the Phonon voice model are downloaded at runtime and are not redistributed in this repository; Qwen and Phonon are licensed under Apache-2.0 and Whisper weights under MIT by their authors.

## Bip (Andrii Boiko)

Source: https://github.com/B0yko/bip

The `bip/` directory is teammate Andrii Boiko's Bip, imported with its full git history: the Python daemon (`bip/core/`), BipNative (`bip/swift/`), BipOverlay (`bip/overlay/`), the Distil Labs data, configs and evals (`bip/distil/`, `bip/out/`), benchmarks, scripts, tests and docs.
BIP's engine drives its 21-tool schema, deterministic firewall (`bip/core/security.py`) and BipNative native actions through `engine/bip_executor.py` and `engine/system_control.py`.
Bip is published under the MIT License (`bip/pyproject.toml`), Copyright (c) 2026 Andrii Boiko; the MIT terms are reproduced in full under codenotch below.

## codenotch

Source: https://github.com/vinzdg/codenotch

BIP's notch (`app/Sources/PlovApp/Notch/` and the edge, placement and drag maths in `app/Sources/PlovCore/NotchGeometry.swift`) adapts codenotch's notch window architecture, `SideNotchShape` flare geometry, `NotchPlacement` edge maths, sticky-edge dragging, follow spring, hit-testing hosting view, tooltip silhouette and `NotchMotion` springs.

```
MIT License

Copyright (c) 2026 Vinz

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## Handy

Source: https://github.com/cjpais/Handy

BIP's local Whisper dictation subsystem (`app/Sources/PlovCore/DictationCoordinatorStateMachine.swift`, `SmoothedVoiceActivityDetector.swift`, `DictationTextProcessor.swift`, `PasteTransactionState.swift`, and `app/Sources/PlovApp/ReliablePasteController.swift`, `DictationModelManager.swift`, `DictationWhisperEngine.swift`, `DictationHistoryStore.swift`, `DictationController.swift`) ports Handy's architecture to Swift, including push-to-talk / toggle / hold-or-toggle coordination with release grace and busy-pipeline parity, smoothed pre-roll/hangover VAD, receipt-sequenced `NSPasteboard` promise paste with concealment markers and guarded clipboard restoration, isolated worker supervision with idle unload, model download management, and filler/stutter/custom-word transcript post-processing.

```
MIT License

Copyright (c) 2025 CJ Pais

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## whisper.cpp

Source: https://github.com/ggml-org/whisper.cpp

BIP uses `whisper-server` / `whisper-cli` and `ggml-large-v3-turbo` weights (`ggerganov/whisper.cpp`) for local Apple Silicon Metal dictation inference.

```
MIT License

Copyright (c) 2023-2025 The ggml authors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## clicky

Source: https://github.com/farzaa/clicky

BIP's menu bar shell, non-activating floating panel (`app/Sources/PlovApp/BuddyPanel.swift`), click-through overlay window (`app/Sources/PlovApp/OverlayWindow.swift`) and menu bar controller (`app/Sources/PlovApp/MenuBarController.swift`) are modeled on its macOS companion architecture.

```
MIT License

Copyright (c) 2026 Farza

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## bot-avatars and border-beam

Source: https://github.com/Jakubantalik/Libraries.dev (npm packages `bot-avatars` and `border-beam`)

`buddy-ui/` and `web/` depend on these packages for BIP's ghost buddy and animated state borders.
The native SwiftUI ghost (`app/Sources/PlovApp/PlovGhostBuddyView.swift`) and border beam (`app/Sources/PlovApp/BorderBeamView.swift`) mirror their look.

```
MIT License

Copyright (c) 2026 Jakub Antalik

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
